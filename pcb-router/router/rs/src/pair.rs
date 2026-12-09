//! Coupled differential-pair routing (ARCH §3.2 with amendment A12; design\K5.md). Owner: B.
//!
//! MODULE TEST (design\unified\MERGED.md §5, audit R18 / class M): `pcbr pair` starts array balls from the human's
//! escape copper in its second argument (`escape_walk`) and keeps that copper. Its results are a module test that
//! starts from human escape copper, and are quoted only with that label (STAT `module_test human_escapes`) and in
//! the three arms of results\AUDIT_LEAK.md §7. The leak-free module number is arm (c), an empty routes file as the
//! second argument; its STAT reads `module_test none`.
//!
//! v1 (M5 prep) runs standalone (`pcbr pair`): only the board's diff pairs are routed, every other net is
//! absent; balls of pin arrays start from fixed escape points taken from the human copper (which is kept).
//!
//! Per pair:
//! - terminals: the pad pair at each end, or for array balls the point where the human's escape copper first
//!   leaves the array box (that copper is kept, flag `F`);
//! - ports at each end (lattice node, heading d away from the terminals, side of P): legs from each terminal to
//!   the run start, one or two octilinear segments whose last one meets the run at 45° or continues it, never
//!   parallel to the partner out of the gap window unless inside its own pad (A12 (a)); scored by the exact
//!   uncoupled length and skew they make;
//! - centreline A* on C's lattice (read-only use of `lattice`): state (node, heading, turn balance #R − #L,
//!   straight-run counter); a run move is legal when both offset segments, lengthened by the outer mitre
//!   overhang, pass `legal_segment`; a via move places a via pair across the heading at the minimum pitch with
//!   pure 45° legs (A12 (b)); the goal cost prices the remaining skew (ports' skew + 0.828·s per unbalanced turn)
//!   at the bump rate;
//! - realisation: P/N = centreline ± h with mitred corners on integer offset lines (diagonal offsets rounded
//!   outward, so every mitre vertex is an exact integer intersection);
//! - skew left over is closed by triangular bumps on the shorter track (A12 (c));
//! - every emitted pair is checked by the checker (every item legal against everything) and by
//!   `length::diff_pair` with the pair's own per-layer gap window (KiCad's coupling, K5).
//!
//! v2: single-net fallback on C's lattice A* (`astar::Astar` with a checker-backed `Oracle`, strict, vias allowed,
//! on a window lattice aligned with the pair lattice): a connection neither the coupled search nor the 1-2 segment
//! uncoupled fallback made is routed net by net (P, then N clear of it; N first on failure). Pairs whose pad
//! groups do not match (topology), whose array escapes have no common routable layer (no-escape) or whose array
//! ball sits inside the chain are routed as two single-net chains (each array ball from its own first escape
//! exit, or from the pad). Such pairs count `astar=` connections; their coupling is whatever the paths give.
//!
//! v3 (ARCH A15): the net-class diff-pair width and gap are preferred values; where they give no port at some end
//! the pair runs on the fallback geometry G1: the class's DRC minimum width on the layer (`dw_min`) and the gap
//! max(gap-window minimum + 2 µm, P–N clearance), from rules only. `PCBR_HUMAN_REF=1` (measurement only) restores
//! the old fallback, the human's own widths and gap (the board's PAIRGEO records, FORMAT item 29; raised to the
//! class's DRC minimum, clamped into the gap window). Centreline search weighted (g + 2·h; PCBR_PAIR_HW) with an
//! exact retry for pairs it leaves unclean. Ball fields without an S0 array region are found from the pad pattern;
//! pads within 0.3 mm or touching are one terminal (termination parts under a ball). Pairs with one pad node per
//! net are "nothing" (not counted). Skew: accordions on the short track's uncoupled segments
//! first, then bumps.
use crate::astar::{Astar, Endpoint, Oracle, Spec};
use crate::board::{encode_str, layer_bit, Board, CRule, LayerId, LayerSet, Lit, NetId, PadId, ProfId, SpanId, KIND_TRACK};
use crate::check::Checker;
use crate::geom::{shape_ge, shapes_touch, BBox, Pt, Shape};
use crate::index::ItemId;
use crate::lattice::{Lattice, DIRS};
use crate::length;
use crate::routes::{Routes, Track, Via};
use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::time::Instant;

/// M5 skew closure, the post-pass (PCBR_PAIR_CLOSE=post): a child module, it uses `PairRouter`'s private fields
#[path = "pair_close.rs"]
mod close;
/// PE1 pair escapes from the balls (PCBR_PAIR_ESC=ball): a child module, it uses PairRouter's private fields
#[path = "pair_esc.rs"]
mod esc;

const SQRT2: f64 = std::f64::consts::SQRT_2;
/// tan(22.5°) = √2 − 1: at a 45° mitre the offset vertices sit h·tan(22.5°) before / past the centreline node
const TAN225: f64 = SQRT2 - 1.0;
/// mm of uncoupled length per mm of skew closed by a triangular bump (K5)
const BUMP_RATE: f64 = 2.41;

// ---------------------------------------------------------------------------------------------- integer geometry

#[inline]
fn dv(k: usize) -> Pt {
    Pt::new(DIRS[k % 8].0, DIRS[k % 8].1)
}
#[inline]
fn add(a: Pt, b: Pt) -> Pt {
    Pt::new(a.x + b.x, a.y + b.y)
}
#[inline]
fn sub(a: Pt, b: Pt) -> Pt {
    Pt::new(a.x - b.x, a.y - b.y)
}
#[inline]
fn mul(a: Pt, t: i64) -> Pt {
    Pt::new(a.x * t, a.y * t)
}
#[inline]
fn cross(a: Pt, b: Pt) -> i128 {
    a.x as i128 * b.y as i128 - a.y as i128 * b.x as i128
}
#[inline]
fn dlen(a: Pt, b: Pt) -> f64 {
    length::seg_len(a, b)
}
#[inline]
fn rot(k: usize, t: i64) -> usize {
    (k as i64 + t).rem_euclid(8) as usize
}
/// Line constant of heading k through x: lat_k(x) = −cross(v_k, x). It grows towards the heading's left side
/// (`dv(k + 6)`, y down): one unit per nm on axis headings, √2 units per nm on diagonal ones.
#[inline]
fn lat(k: usize, x: Pt) -> i128 {
    -cross(dv(k), x)
}
/// Smallest r >= 0 with r² >= n.
fn isqrt_ceil(n: i128) -> i64 {
    if n <= 0 {
        return 0;
    }
    let mut r = (n as f64).sqrt() as i128;
    while r * r < n {
        r += 1;
    }
    while r > 0 && (r - 1) * (r - 1) >= n {
        r -= 1;
    }
    r as i64
}
/// lat units of a lateral offset h: h on axis headings, ceil(h·√2) on diagonals (rounded outward).
#[inline]
fn kmag(k: usize, h: i64) -> i64 {
    if k % 2 == 0 {
        h
    } else {
        isqrt_ceil(2 * h as i128 * h as i128)
    }
}
/// Integer offset vector u with lat_k(u) = sigma·kmag(k, h) (sigma = +1: left of heading k, −1: right).
fn offv(k: usize, h: i64, sigma: i64) -> Pt {
    let kk = kmag(k, h);
    let nrm = dv(k + 6);
    if k % 2 == 0 {
        mul(nrm, sigma * kk)
    } else {
        add(mul(nrm, sigma * (kk / 2)), mul(dv(k + 7), sigma * (kk % 2)))
    }
}
/// Intersection of lat_k1(x) = c1 and lat_k2(x) = c2 (exact; None when parallel or not integer).
fn isect(k1: usize, c1: i128, k2: usize, c2: i128) -> Option<Pt> {
    let (v1, v2) = (dv(k1), dv(k2));
    let det = cross(v1, v2);
    if det == 0 {
        return None;
    }
    let xn = v1.x as i128 * c2 - v2.x as i128 * c1;
    let yn = v1.y as i128 * c2 - v2.y as i128 * c1;
    if xn % det != 0 || yn % det != 0 {
        return None;
    }
    Some(Pt::new((xn / det) as i64, (yn / det) as i64))
}
/// (heading, multiple) with b = a + t·v_k, t > 0, if b − a is octilinear.
fn dir_to(a: Pt, b: Pt) -> Option<(usize, i64)> {
    let (dx, dy) = (b.x - a.x, b.y - a.y);
    if (dx == 0 && dy == 0) || (dx != 0 && dy != 0 && dx.abs() != dy.abs()) {
        return None;
    }
    let k = DIRS.iter().position(|&d| d == (dx.signum(), dy.signum()))?;
    Some((k, dx.abs().max(dy.abs())))
}
/// Signed turn from heading a to heading b in 45° steps (−3..=4); + = clockwise on screen (right).
#[inline]
fn turn(a: usize, b: usize) -> i32 {
    let t = ((b + 8 - a) % 8) as i32;
    if t > 4 {
        t - 8
    } else {
        t
    }
}
fn plen(p: &[Pt]) -> f64 {
    p.windows(2).map(|w| dlen(w[0], w[1])).sum()
}
/// Drop repeated points and merge collinear consecutive segments (same heading).
fn simplify(p: &[Pt]) -> Vec<Pt> {
    let mut out: Vec<Pt> = Vec::with_capacity(p.len());
    for &q in p {
        if out.last() == Some(&q) {
            continue;
        }
        if out.len() >= 2 {
            let (a, b) = (out[out.len() - 2], out[out.len() - 1]);
            if let (Some((k1, _)), Some((k2, _))) = (dir_to(a, b), dir_to(b, q)) {
                if k1 == k2 {
                    out.pop();
                }
            }
        }
        out.push(q);
    }
    out
}

// ---------------------------------------------------------------------------------------------- rules

/// The pair's DRU rules (KiCad: the last matching rule of each constraint type wins).
#[derive(Clone, Debug, Default)]
pub struct PairRules {
    /// per copper layer: (min, opt, max) of `diff_pair_gap`
    pub gap: Vec<(Option<i64>, Option<i64>, Option<i64>)>,
    pub gap_rule: Vec<Option<usize>>,
    pub unc_max: Option<i64>,
    /// intra-pair skew tolerance (`skew` with `within_diff_pairs`)
    pub skew_max: Option<i64>,
    /// PCBR_PAIR_CLASSGAP=1: the pair's gap comes only from S0's implicit net-class DP rows (`implicit:class_dp`) and it
    /// has no DRU diff_pair_gap or diff_pair_uncoupled rule: KiCad checks nothing for it, so it is reported apart
    pub class_gap_only: bool,
}

/// Does rule `r` apply to a track of `net` (A part on the track, B part `* *`)? Region literals depend on the
/// position: a negated one is taken to hold, a positive one not.
fn rule_holds_track(b: &Board, r: &CRule, net: NetId) -> bool {
    if r.terms.is_empty() {
        return true;
    }
    let cls = b.nets[net as usize].cls;
    r.terms.iter().any(|&t| {
        let term = &b.cterms[t];
        let cls_ok = term.a.cls.as_ref().map_or(true, |v| v.contains(&cls));
        let lits_ok = term.a.lits.iter().all(|l| match l {
            Lit::Kind(k, neg) => (k & KIND_TRACK != 0) != *neg,
            Lit::Region(_, neg) => *neg,
        });
        cls_ok && lits_ok && term.b.is_any()
    })
}

/// The `skew` CRULE that wins for the tracks of `net` (the last matching one), if any.
fn net_skew_rule(b: &Board, net: NetId) -> Option<usize> {
    b.crules.iter().enumerate().filter(|(_, cr)| cr.tname == "skew" && rule_holds_track(b, cr, net)).map(|(k, _)| k).last()
}

/// KiCad's group skew on the final copper: per `skew` rule without `within_diff_pairs`, every net it wins for that
/// has copper is compared with the longest such net (|length − longest| > max is a violation). Returns those nets.
fn group_skew_bad(b: &Board, routes: &Routes) -> HashSet<NetId> {
    let lens = length::drc_net_lengths(b, routes);
    let mut has_cu = vec![false; b.nets.len()];
    for t in &routes.tracks {
        has_cu[t.net as usize] = true;
    }
    for v in &routes.vias {
        has_cu[v.net as usize] = true;
    }
    let mut groups: HashMap<usize, Vec<NetId>> = HashMap::new();
    for net in 1..b.nets.len() as NetId {
        if !has_cu[net as usize] {
            continue;
        }
        if let Some(k) = net_skew_rule(b, net) {
            if !b.crules[k].args.iter().any(|a| a == "within_diff_pairs") {
                groups.entry(k).or_default().push(net);
            }
        }
    }
    let mut bad = HashSet::new();
    for (k, nets) in &groups {
        let Some(mx) = b.crules[*k].max else { continue };
        let top = nets.iter().map(|&n| lens[n as usize]).fold(0.0, f64::max);
        for &n in nets {
            if (lens[n as usize] - top).abs() > mx as f64 {
                bad.insert(n);
            }
        }
    }
    bad
}

pub fn pair_rules(b: &Board, p: NetId) -> PairRules {
    let nl = b.layers.len();
    // S0's implicit net-class DP gap rows (name `implicit:class_dp`, appended after the DRU rows; A, 11-15) are read
    // only with PCBR_PAIR_CLASSGAP=1, and a DRU diff_pair_gap row on a layer wins over them whatever the order
    let classgap = std::env::var("PCBR_PAIR_CLASSGAP").is_ok_and(|s| s == "1");
    let mut r = PairRules { gap: vec![(None, None, None); nl], gap_rule: vec![None; nl], ..Default::default() };
    let mut gap_dru = vec![false; nl];
    for (k, cr) in b.crules.iter().enumerate() {
        if !rule_holds_track(b, cr, p) {
            continue;
        }
        let implicit = cr.name.starts_with("implicit:");
        if implicit && !classgap {
            continue;
        }
        match cr.tname.as_str() {
            "diff_pair_gap" => {
                for l in 0..nl {
                    if cr.layers & layer_bit(l as LayerId) != 0 && !(implicit && gap_dru[l]) {
                        r.gap[l] = (cr.min, cr.opt, cr.max);
                        r.gap_rule[l] = Some(k);
                        gap_dru[l] |= !implicit;
                    }
                }
            }
            "diff_pair_uncoupled" if !implicit => r.unc_max = cr.max,
            "skew" if !implicit => {
                r.skew_max = if cr.args.iter().any(|a| a == "within_diff_pairs") { cr.max } else { None };
            }
            _ => {}
        }
    }
    r.class_gap_only = classgap && r.unc_max.is_none() && r.gap_rule.iter().any(|g| g.is_some()) && !gap_dru.iter().any(|&d| d);
    r
}

// ---------------------------------------------------------------------------------------------- terminals

/// Where a pair's legs start: a pad centre, or the end of a fixed escape.
#[derive(Clone, Debug)]
pub struct Term {
    pub pt: Pt,
    pub layers: LayerSet,
    pub pad: Option<PadId>,
    /// PE1 (ball mode): a ball of array `arr` (index into `esc::Pe::arrs`)
    pub arr: Option<u32>,
    /// PE1: an exit terminal (heading out of the array, side of P): its only port is the zero-leg class port
    pub dir: Option<(usize, i64)>,
}

/// Pin-array footprints (>= 30 SMD pads, >= 5 rows and columns, a regular grid with >= 9 inner pads, or an irregular
/// ball field by the nearest-neighbour test below): their pad-centre box inflated by half a pitch.
fn array_fps(b: &Board) -> HashMap<u32, BBox> {
    // SMD pads only: a grid of through-hole pins (magnetics, PGA) is reached directly, a ball grid is not
    let mut per: HashMap<u32, Vec<Pt>> = HashMap::new();
    for pad in &b.pads {
        if pad.attr == crate::board::PadAttr::Smd {
            per.entry(pad.fp).or_default().push(pad.pos);
        }
    }
    let mut out = HashMap::new();
    for (fp, pts) in per {
        if pts.len() < 30 {
            continue;
        }
        let mut xs: Vec<i64> = pts.iter().map(|p| p.x).collect();
        let mut ys: Vec<i64> = pts.iter().map(|p| p.y).collect();
        xs.sort_unstable();
        xs.dedup();
        ys.sort_unstable();
        ys.dedup();
        if xs.len() < 5 || ys.len() < 5 {
            continue;
        }
        let pitch = |v: &[i64]| v.windows(2).map(|w| w[1] - w[0]).filter(|&d| d > 1000).min().unwrap_or(0);
        let (px, py) = (pitch(&xs), pitch(&ys));
        let mut bb = BBox::EMPTY;
        for p in &pts {
            bb.add_pt(*p);
        }
        // a grid: at least 9 pads with a neighbour one pitch away in all four axis directions (connectors with two
        // or three rows have none)
        let grid = px > 0 && py > 0 && px <= 1_600_000 && py <= 1_600_000 && {
            let near = |a: Pt, dx: i64, dy: i64| pts.iter().any(|q| (q.x - a.x - dx).abs() <= px / 4 && (q.y - a.y - dy).abs() <= py / 4);
            // (staggered arrays: the four diagonal neighbours)
            let inner = pts
                .iter()
                .filter(|&&a| (near(a, px, 0) && near(a, -px, 0) && near(a, 0, py) && near(a, 0, -py)) || (near(a, px, py) && near(a, -px, py) && near(a, px, -py) && near(a, -px, -py)))
                .count();
            inner >= 9
        };
        if grid {
            out.insert(fp, BBox { x0: bb.x0 - px / 2, y0: bb.y0 - py / 2, x1: bb.x1 + px / 2, y1: bb.y1 + py / 2 });
            continue;
        }
        // irregular ball fields (several sub-grids, depopulated or checkerboard regions: H42 U4, where the unique
        // coordinates are 30 um apart): r0 = the most common nearest-neighbour distance (10 um bins); at least 9 pads
        // with neighbours within 1.5 r0 in all four quadrants
        let mut nnd: HashMap<i64, usize> = HashMap::new();
        for (i, a) in pts.iter().enumerate() {
            let m = pts.iter().enumerate().filter(|&(j, _)| j != i).map(|(_, q)| dlen(*a, *q)).fold(f64::MAX, f64::min);
            *nnd.entry((m / 10_000.0).round() as i64 * 10_000).or_default() += 1;
        }
        let Some((&r0, _)) = nnd.iter().max_by_key(|&(&r, &n)| (n, -r)) else { continue };
        if r0 <= 0 || r0 > 1_600_000 {
            continue;
        }
        let inner = pts
            .iter()
            .filter(|&&a| {
                let mut quad = [false; 4];
                for q in &pts {
                    let (dx, dy) = (q.x - a.x, q.y - a.y);
                    if (dx, dy) == (0, 0) || dlen(a, *q) > 1.5 * r0 as f64 {
                        continue;
                    }
                    let ang = (dy as f64).atan2(dx as f64).to_degrees().rem_euclid(360.0);
                    quad[(((ang + 45.0) % 360.0) / 90.0) as usize % 4] = true;
                }
                quad.iter().all(|&x| x)
            })
            .count();
        if inner >= 9 {
            out.insert(fp, BBox { x0: bb.x0 - r0 / 2, y0: bb.y0 - r0 / 2, x1: bb.x1 + r0 / 2, y1: bb.y1 + r0 / 2 });
        }
    }
    out
}

fn inside_box(bb: &BBox, p: Pt) -> bool {
    p.x >= bb.x0 && p.x <= bb.x1 && p.y >= bb.y0 && p.y <= bb.y1
}

/// Human copper of one net: track and via indices.
struct NetCopper {
    tracks: Vec<usize>,
    vias: Vec<usize>,
}

/// Does a point lie on the pad's copper on `layer`?
fn on_pad(b: &Board, pad: PadId, layer: LayerId, p: Pt) -> bool {
    let dot = Shape::Circle { c: p, r: 0 };
    b.pads[pad as usize].cu.iter().any(|&s| {
        let st = &b.statics[s as usize];
        st.layers & layer_bit(layer) != 0 && shapes_touch(&dot, &st.shape)
    })
}

/// One candidate end of the human's escape from an array ball: the terminal and the human track / via indices
/// from the pad to it, and how many items it lies past the first exit from the array box.
#[derive(Clone, Debug)]
struct EscCand {
    term: Term,
    ts: Vec<usize>,
    vs: Vec<usize>,
    depth: usize,
}

/// Items followed past the box exit when looking for the P / N terminals closest to each other.
const ESC_BEYOND: usize = 40;
/// how far past the array box such a candidate may lie (nm)
const ESC_NEAR: i64 = 2_000_000;

/// MODULE TEST: this reads the human's routed copper (MERGED.md §5). A pair whose terminal comes from here starts
/// from, and keeps, the human's escape copper (PAIR `hesc=` > 0, STAT `module_test human_escapes`).
/// The human's escape from an array ball: breadth first along the net's copper from the pad (never through another
/// pad of the net); every item end outside the array box within ESC_BEYOND items of the first exit on its branch is
/// a candidate terminal.
fn escape_walk(b: &Board, human: &Routes, nc: &NetCopper, pad: PadId, abox: &BBox) -> Vec<EscCand> {
    #[derive(Clone, Copy)]
    struct Node {
        p: Pt,
        layers: LayerSet,
        via: Option<usize>,
        prev: usize,
        item: (bool, usize),
        /// items since the branch left the box (0 = still inside)
        out: usize,
    }
    let mut nodes: Vec<Node> = Vec::new();
    let mut seen_t: HashSet<usize> = HashSet::new();
    let mut seen_v: HashSet<usize> = HashSet::new();
    let span_layers = |vi: usize| b.spans[human.vias[vi].span as usize].layers();
    let outv = |p: Pt, prev_out: usize| if prev_out > 0 { prev_out + 1 } else if inside_box(abox, p) { 0 } else { 1 };
    for &ti in &nc.tracks {
        let t = &human.tracks[ti];
        for (e, o) in [(t.a, t.b), (t.b, t.a)] {
            if !seen_t.contains(&ti) && on_pad(b, pad, t.layer, e) {
                seen_t.insert(ti);
                nodes.push(Node { p: o, layers: layer_bit(t.layer), via: None, prev: usize::MAX, item: (true, ti), out: outv(o, 0) });
            }
        }
    }
    for &vi in &nc.vias {
        let v = &human.vias[vi];
        let lm = span_layers(vi);
        if (0..b.layers.len()).any(|l| lm & layer_bit(l as LayerId) != 0 && on_pad(b, pad, l as LayerId, v.p)) {
            seen_v.insert(vi);
            nodes.push(Node { p: v.p, layers: lm, via: Some(vi), prev: usize::MAX, item: (false, vi), out: outv(v.p, 0) });
        }
    }
    let net = b.pads[pad as usize].net;
    let mut out: Vec<EscCand> = Vec::new();
    let mut i = 0;
    while i < nodes.len() && nodes.len() < 4000 {
        let nd = nodes[i];
        if nd.out > 0 {
            let (mut ts, mut vs) = (Vec::new(), Vec::new());
            let mut j = i;
            loop {
                let x = nodes[j];
                if x.item.0 {
                    ts.push(x.item.1);
                } else {
                    vs.push(x.item.1);
                }
                if x.prev == usize::MAX {
                    break;
                }
                j = x.prev;
            }
            ts.reverse();
            vs.reverse();
            out.push(EscCand { term: Term { pt: nd.p, layers: nd.layers, pad: None, arr: None, dir: None }, ts, vs, depth: nd.out - 1 });
            if nd.out > ESC_BEYOND {
                i += 1;
                continue;
            }
        }
        // the walk does not pass another pad of the net (that is a connection of its own, not an escape); pads of the
        // ball's own terminal node (a termination resistor under the ball) are part of the escape
        if b.net_pads[net as usize].iter().any(|&q| q != pad && !same_node(b, pad, q) && (0..b.layers.len()).any(|l| nd.layers & layer_bit(l as LayerId) != 0 && on_pad(b, q, l as LayerId, nd.p))) {
            i += 1;
            continue;
        }
        let land = nd.via.map(|vi| human.vias[vi].dia / 2).unwrap_or(0);
        for &ti in &nc.tracks {
            if seen_t.contains(&ti) {
                continue;
            }
            let t = &human.tracks[ti];
            if nd.layers & layer_bit(t.layer) == 0 {
                continue;
            }
            for (e, o) in [(t.a, t.b), (t.b, t.a)] {
                let near = if land > 0 { dlen(e, nd.p) <= land as f64 } else { e == nd.p };
                if near && !seen_t.contains(&ti) {
                    seen_t.insert(ti);
                    nodes.push(Node { p: o, layers: layer_bit(t.layer), via: None, prev: i, item: (true, ti), out: outv(o, nd.out) });
                }
            }
        }
        if nd.via.is_none() {
            for &vi in &nc.vias {
                if seen_v.contains(&vi) {
                    continue;
                }
                let v = &human.vias[vi];
                if dlen(v.p, nd.p) <= (v.dia / 2) as f64 && span_layers(vi) & nd.layers != 0 {
                    seen_v.insert(vi);
                    nodes.push(Node { p: v.p, layers: span_layers(vi), via: Some(vi), prev: i, item: (false, vi), out: outv(v.p, nd.out) });
                }
            }
        }
        i += 1;
    }
    out
}

/// The P and N escape ends to start from: the candidate pair sharing a layer closest together (a few items past
/// the exit cost 0.2 mm each, so the first exits win when they are already close).
fn pick_escapes(cp: &[EscCand], cn: &[EscCand], routable: LayerSet, abox: Option<&BBox>) -> Option<(EscCand, EscCand)> {
    // a candidate past the first exit must stay within ESC_NEAR of the array box (the escape, not the human's route),
    // and both ends must share a layer the pair can be routed on
    let near = |c: &EscCand| {
        c.depth == 0
            || abox.map_or(true, |bb| {
                let dx = (bb.x0 - c.term.pt.x).max(c.term.pt.x - bb.x1).max(0);
                let dy = (bb.y0 - c.term.pt.y).max(c.term.pt.y - bb.y1).max(0);
                dx.max(dy) <= ESC_NEAR
            })
    };
    let mut best: Option<(f64, usize, usize)> = None;
    for (i, a) in cp.iter().enumerate() {
        if a.term.layers & routable == 0 || !near(a) {
            continue;
        }
        for (j, c) in cn.iter().enumerate() {
            if a.term.layers & c.term.layers & routable == 0 || !near(c) {
                continue;
            }
            let v = dlen(a.term.pt, c.term.pt) + 200_000.0 * (a.depth + c.depth) as f64;
            if best.map_or(true, |b| v < b.0) {
                best = Some((v, i, j));
            }
        }
    }
    best.map(|(_, i, j)| (cp[i].clone(), cn[j].clone()))
}

/// One net's escape end for a single-net chain: the earliest exit on a layer the pair can be routed on, within
/// ESC_NEAR of the array box past the first exit.
fn pick_escape_one(c: &[EscCand], routable: LayerSet, bb: &BBox) -> Option<EscCand> {
    let near = |e: &EscCand| {
        let dx = (bb.x0 - e.term.pt.x).max(e.term.pt.x - bb.x1).max(0);
        let dy = (bb.y0 - e.term.pt.y).max(e.term.pt.y - bb.y1).max(0);
        e.depth == 0 || dx.max(dy) <= ESC_NEAR
    };
    c.iter().filter(|e| e.term.layers & routable != 0 && near(e)).min_by_key(|e| e.depth).cloned()
}

// ---------------------------------------------------------------------------------------------- per-pair geometry

/// Track geometry of the pair on one layer.
#[derive(Clone, Copy, Debug)]
struct Geo {
    pid_p: ProfId,
    pid_n: ProfId,
    wp: i64,
    wn: i64,
    gap: i64,
    /// centre distances of P and N from the centreline (hp + hn = gap + (wp + wn)/2)
    hp: i64,
    hn: i64,
    gmin: Option<i64>,
    gmax: Option<i64>,
}

impl Geo {
    fn h(&self, is_p: bool) -> i64 {
        if is_p {
            self.hp
        } else {
            self.hn
        }
    }
    fn pid(&self, is_p: bool) -> ProfId {
        if is_p {
            self.pid_p
        } else {
            self.pid_n
        }
    }
    fn s(&self) -> i64 {
        self.hp + self.hn
    }
}

/// A port: run start node, heading d (away from the terminals), side of P (+1: left of d), the legs from the
/// terminals to the run start and the uncoupled length and skew (P − N) they make.
#[derive(Clone, Debug)]
struct Port {
    node: u32,
    d: usize,
    sigma: i64,
    leg_p: Vec<Pt>,
    leg_n: Vec<Pt>,
    u: f64,
    skew: f64,
    score: f64,
    /// P2: the port's legal leg pairs (P leg, N leg, u, skew), best score first (the port's own legs), at most
    /// `P2_ALTS` with distinct skews; empty without P2
    alts: Vec<(Vec<Pt>, Vec<Pt>, f64, f64)>,
    /// P1 (PCBR_PAIR_VTERM=1): 0 for a port at the terminals themselves, k > 0 for a port built from the k-th via
    /// terminal of its end (`vterm_seg`); `g0` is the cost added at the port (the via pair), 0 for pad ports
    vt: u8,
    g0: f64,
}

/// P2: leg alternatives kept per port
const P2_ALTS: usize = 6;
/// P1: via terminals offered per single-layer pad end
const P1_SITES: usize = 6;
/// P2: share of the uncoupled budget a connection's goal may use
const P2_BUDGET: f64 = 0.95;

/// One or two octilinear segments from t to j whose last one runs along d−1, d or d+1 (corner at the run start at
/// most 45°), the corner between them at most 90°; shortest first.
fn leg_shapes(t: Pt, j: Pt, d: usize) -> Vec<Vec<Pt>> {
    if t == j {
        return vec![vec![t]];
    }
    let mut out: Vec<(f64, Vec<Pt>)> = Vec::new();
    let dd = sub(j, t);
    for e2 in [rot(d, -1), d, rot(d, 1)] {
        if let Some((k, _)) = dir_to(t, j) {
            if k == e2 {
                out.push((dlen(t, j), vec![t, j]));
            }
        }
        let v2 = dv(e2);
        for e1 in 0..8 {
            let df = turn(e1, e2).abs();
            if !(df == 1 || df == 2) {
                continue;
            }
            let v1 = dv(e1);
            let det = cross(v1, v2);
            let (an, bn) = (cross(dd, v2), cross(v1, dd));
            if an % det != 0 || bn % det != 0 {
                continue;
            }
            let (a, bb) = (an / det, bn / det);
            if a <= 0 || bb <= 0 {
                continue;
            }
            let k = add(t, mul(v1, a as i64));
            out.push((dlen(t, k) + dlen(k, j), vec![t, k, j]));
        }
    }
    out.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    out.dedup_by(|a, b| a.1 == b.1);
    out.into_iter().map(|x| x.1).collect()
}

/// Octilinear paths of one or two segments from a to b (corner at most 90°), shortest first.
fn oct_paths(a: Pt, b: Pt) -> Vec<Vec<Pt>> {
    let mut all: Vec<Vec<Pt>> = Vec::new();
    for d in (0..8).step_by(3) {
        all.extend(leg_shapes(a, b, d));
    }
    for d in [1usize, 2, 4, 5, 7] {
        all.extend(leg_shapes(a, b, d));
    }
    all.sort_by(|x, y| plen(x).partial_cmp(&plen(y)).unwrap());
    all.dedup();
    all
}

/// Parallel P and N pieces whose projections overlap must sit inside the gap window, unless one lies wholly on
/// its own pad (KiCad: a pad its track does not leave is copper between them).
fn coupling_ok(b: &Board, g: &Geo, layer: LayerId, pp: &[(Pt, Pt, Option<PadId>)], nn: &[(Pt, Pt, Option<PadId>)]) -> bool {
    coupling_ok_within(b, g, layer, pp, nn, f64::MAX)
}

/// `coupling_ok` for parallel pieces at most `maxd` apart (gap); farther ones are left to the exact measure (an
/// obstacle between them, often the pair's own copper, keeps KiCad from coupling them).
fn coupling_ok_within(b: &Board, g: &Geo, layer: LayerId, pp: &[(Pt, Pt, Option<PadId>)], nn: &[(Pt, Pt, Option<PadId>)], maxd: f64) -> bool {
    let inside = |x: Pt, y: Pt, pad: Option<PadId>| pad.is_some_and(|p| on_pad(b, p, layer, x) && on_pad(b, p, layer, y));
    for &(a, bq, pa) in pp {
        let Some((k1, _)) = dir_to(a, bq) else { continue };
        for &(c, d, pn) in nn {
            let Some((k2, _)) = dir_to(c, d) else { continue };
            if k1 % 4 != k2 % 4 {
                continue;
            }
            let v = dv(k1);
            let pr = |x: Pt| x.x as i128 * v.x as i128 + x.y as i128 * v.y as i128;
            let (s0, s1) = (pr(a).min(pr(bq)), pr(a).max(pr(bq)));
            let (t0, t1) = (pr(c).min(pr(d)), pr(c).max(pr(d)));
            if s1.min(t1) - s0.max(t0) <= 0 {
                continue;
            }
            if inside(a, bq, pa) || inside(c, d, pn) {
                continue;
            }
            let dist = (lat(k1, c) - lat(k1, a)).abs() as f64 / if k1 % 2 == 0 { 1.0 } else { SQRT2 };
            let gap = dist - (g.wp + g.wn) as f64 / 2.0;
            if gap > maxd {
                continue;
            }
            if g.gmin.is_some_and(|m| gap < m as f64) || g.gmax.is_some_and(|m| gap > m as f64) {
                return false;
            }
        }
    }
    true
}

/// Track a-b runs coupled with a partner segment: parallel, overlapping projections, gap inside the window (no
/// window maximum: up to twice the pair's gap).
fn coupled_seg(g: &Geo, a: Pt, b: Pt, partner: &[(Pt, Pt, Option<PadId>)]) -> bool {
    let Some((k1, _)) = dir_to(a, b) else { return false };
    let hi = g.gmax.unwrap_or(2 * g.gap) as f64 + 2_000.0;
    let lo = g.gmin.map_or(f64::MIN, |m| m as f64 - 2_000.0);
    partner.iter().any(|&(c, d, _)| {
        let Some((k2, _)) = dir_to(c, d) else { return false };
        if k1 % 4 != k2 % 4 {
            return false;
        }
        let v = dv(k1);
        let pr = |x: Pt| x.x as i128 * v.x as i128 + x.y as i128 * v.y as i128;
        let (s0, s1) = (pr(a).min(pr(b)), pr(a).max(pr(b)));
        let (t0, t1) = (pr(c).min(pr(d)), pr(c).max(pr(d)));
        if s1.min(t1) - s0.max(t0) <= 0 {
            return false;
        }
        let dist = (lat(k1, c) - lat(k1, a)).abs() as f64 / if k1 % 2 == 0 { 1.0 } else { SQRT2 };
        let gap = dist - (g.wp + g.wn) as f64 / 2.0;
        gap >= lo && gap <= hi
    })
}

// ---------------------------------------------------------------------------------------------- the router

#[derive(Clone, Debug, Default)]
pub struct PairStat {
    pub p: NetId,
    pub n: NetId,
    pub status: String,
    pub routed: bool,
    pub clean: bool,
    pub unc: i64,
    pub unc_max: Option<i64>,
    pub skew: i64,
    pub skew_max: Option<i64>,
    pub gap_bad: usize,
    pub vias: usize,
    pub human_vias: usize,
    pub len: i64,
    pub bumps: usize,
    /// accordion periods on the short track's uncoupled segments (skew)
    pub acc: usize,
    /// connections made by the uncoupled fallback
    pub fallbacks: usize,
    /// connections (or, for single-net chains, whole pairs) made by the single-net lattice A*
    pub astar: usize,
    pub pops: usize,
    pub seconds: f64,
    /// why the coupled search did not make the pair's first failed connection ("" = it made them all): the
    /// route_seg reason (no-port:<src>:<tgt>, no-path, no-path-pops, realise, no-side, emit) or the set-up failure
    pub cfail: String,
    /// coupled searches of this pair: pending via moves tested, via pairs legal, searches stopped by the pop cap
    pub vtry: usize,
    pub vok: usize,
    pub capped: usize,
    /// the pair runs on the fallback geometry (A15: the net-class geometry gave no port; G1, or the human's own
    /// widths and gaps under PCBR_HUMAN_REF=1)
    pub hgeo: bool,
    /// the weighted search's result was not clean and the exact search (weight 1) made a better one
    pub hw1: bool,
    /// kept human escape items (tracks + vias) at this pair's array balls (0 = none: the pair is all ours)
    pub hesc: usize,
    /// M1 dogbones: single-layer pad ends tried, ends that got a via pair, connections made from them
    pub dgb_tried: usize,
    pub dgb_found: usize,
    pub dgb_ok: usize,
    /// P1 via terminals (PCBR_PAIR_VTERM=1): connections searched from them, via terminals offered, connections made
    pub vt_tried: usize,
    pub vt_sites: usize,
    pub vt_ok: usize,
    /// (b) stubs: extra pads of merged terminal nodes left unconnected by the pair's copper, and stubs made to them
    pub stub_need: usize,
    pub stub_ok: usize,
    /// out-of-window couplings (gap) the stubs add
    pub stub_gap: usize,
    /// P2 (`PairRouter::p2_diag` of the kept route): connections where the budget refusal acted, searches that ended
    /// on a refused goal, port leg alternatives used; and the gap re-search: 0 not tried, 1 tried and not kept, 2 kept
    pub p2: [usize; 3],
    pub p2_gap: u8,
    /// PCBR_PAIR_CLASSGAP=1: routed only for an implicit net-class DP gap row (`PairRules::class_gap_only`)
    pub class_gap: bool,
    /// PE1 (ball mode): one letter per array end of the kept route's connections (`0` balls: the class pair or M1
    /// from the balls, `n` E1, `v` E2, `-` none: a fallback or not routed), and the first escape failure's reason
    pub esc: String,
    pub esc_fail: String,
    /// PE1: the array (`Pe::arrs` index) of each letter of `esc`
    pub esc_arr: Vec<u32>,
    /// PCBR_PAIR_ESC_LYR=1: the fewest free layers at the gate over the pair's failed escapes (`gate_free_end`)
    pub lyr: Option<usize>,
    /// open pad groups of P plus those of N in the final output, escapes included (`length::net_open`, KiCad's
    /// connectivity rules); 0 = both nets complete. KiCad's own unconnected list is capped at 499 items, which the
    /// unrouted nets of a pair-only board fill.
    pub open: usize,
    /// D0 (design\TUNE_ROOM_DECISION.md §1, read-out only) of the kept route's skew tuning, `accordion` and `bumps`
    /// summed: gable sites skipped because t·u < 2 w, sites refused by the coupling test, sites refused by
    /// `legal_segment` (a test passed coupling and failed legality), devices built and then refused by the measure
    pub tunerej: [usize; 4],
    /// skew closure post-pass (PCBR_PAIR_CLOSE=post, `close`): kept (0/1), gables on uncoupled sites (F), gables on
    /// coupled runs (G), triangles (B), and the reason a pair tried was not kept ("" = `-`); `close_runs`: straight
    /// coupled runs of the short track long enough for one gable (None: the pair was not tried)
    pub close: [usize; 4],
    pub close_why: &'static str,
    pub close_runs: Option<usize>,
}

/// One routed attempt: P and N copper as checker items and as routes records.
#[derive(Default)]
struct Emitted {
    tracks: Vec<Track>,
    vias: Vec<Via>,
    ids: Vec<ItemId>,
    vids: Vec<ItemId>,
    /// the store (set by `route` on the pair it returns, carried by `reemit`; empty on other attempts): the pair's
    /// own pieces as emitted (skew devices included) and its vias, the outward side of each piece, the (b) stubs'
    /// pieces and vias. Post-passes (`close`) rebuild the pair's copper from it.
    pieces: Pieces,
    pvias: PVias,
    sides: Vec<i64>,
    stub_p: Pieces,
    stub_v: PVias,
}

#[derive(Clone)]
struct PairJob {
    p: NetId,
    n: NetId,
    /// the pair's connections in chain order, each from one (P, N) terminal pair to the next
    segs: Vec<[(Term, Term); 2]>,
    geo: Vec<Option<Geo>>,
    /// A15: the human's own widths and gaps per layer, when they differ from `geo` (used where `geo` gives no port)
    geo_h: Option<Vec<Option<Geo>>>,
    rules: PairRules,
    /// fixed human escape copper of this pair (indices into the human routes)
    esc_t: Vec<usize>,
    esc_v: Vec<usize>,
    human_vias: usize,
    /// single-net chains (P, N) instead of `segs`, and why the coupled set-up was not possible
    chains: [Vec<Term>; 2],
    single: Option<String>,
    /// (b): the extra pads of merged terminal nodes (`same_node`): (P net, extra pad, the node's first pad)
    extra: Vec<(bool, PadId, PadId)>,
}

/// Single-net window lattices larger than this are not searched.
const SN_MAX_NODES: u64 = 8_000_000;

/// Checker-backed oracle for one net on a window lattice (C's `astar`): strict legality, no negotiation.
struct NetOrc<'c> {
    chk: &'c Checker,
    lat: &'c Lattice,
    net: NetId,
    pid: &'c [Option<ProfId>],
    /// candidate via spans, fewest layers first
    spans: &'c [SpanId],
    seg_c: HashMap<(u32, u8), bool>,
    via_c: HashMap<(u32, LayerId), Option<SpanId>>,
}

impl Oracle for NetOrc<'_> {
    fn seg(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        let l = self.lat.layer_of(from);
        let pid = self.pid[l as usize]?;
        let ok = match self.seg_c.get(&(from, k as u8)) {
            Some(&ok) => ok,
            None => {
                let (a, b) = (self.lat.node_pos(from), self.lat.node_pos(to));
                let ok = self.chk.segment_static_ok(pid, l, a, b, self.net) && self.chk.legal_segment(pid, l, a, b, self.net).is_empty();
                self.seg_c.insert((from, k as u8), ok);
                self.seg_c.insert((to, ((k + 4) % 8) as u8), ok);
                ok
            }
        };
        ok.then_some((pid, 0))
    }
    fn via(&mut self, from: u32, to: u32) -> Option<u16> {
        let l2 = self.lat.layer_of(to);
        if let Some(r) = self.via_c.get(&(from, l2)) {
            return r.map(|_| 0);
        }
        let l1 = self.lat.layer_of(from);
        let p = self.lat.node_pos(from);
        let mut best = None;
        for &s in self.spans {
            let lm = self.chk.board.spans[s as usize].layers();
            if lm & layer_bit(l1) == 0 || lm & layer_bit(l2) == 0 {
                continue;
            }
            if self.chk.via_rule(self.net, s, p).is_some() && self.chk.legal_via(0, s, p, self.net).is_empty() {
                best = Some(s);
                break;
            }
        }
        self.via_c.insert((from, l2), best);
        best.map(|_| 0)
    }
}

#[derive(Clone, Copy, Debug)]
struct ViaGeo {
    span: SpanId,
    vp: Pt,
    vn: Pt,
    /// centreline steps the via pair spans
    m: u32,
}

#[derive(Clone, Copy)]
struct Rec {
    g: f64,
    par: u64,
    src: u8,
    closed: bool,
    /// turn balance of the path (equal to the key's when the key carries it)
    b: i8,
    /// uncoupled length of the path as the cost prices it: the source port's legs, TAN225·s per turn, the via
    /// pairs' extra legs (P2's budget)
    u: f64,
}

const NOPAR: u64 = u64::MAX;
const SINK: u64 = u64::MAX - 1;
/// heap entry of a pending (not yet tested) via move: index into the search's pending list
const PEND_BIT: u64 = 1 << 62;
const BMAX: i32 = 4;

/// Search key: node, turn balance b = #R − #L (|b| <= 4), heading, straight-run counter (< 16).
#[inline]
fn skey(node: u32, b: i32, d: usize, run: usize) -> u64 {
    ((node as u64) << 16) | (((b + 8) as u64) << 8) | ((d as u64) << 4) | run as u64
}
#[inline]
fn unkey(k: u64) -> (u32, i32, usize, usize) {
    ((k >> 16) as u32, ((k >> 8) & 255) as i32 - 8, ((k >> 4) & 15) as usize, (k & 15) as usize)
}

/// A pair's copper before it is committed: per track piece (is P, layer, points) and vias (is P, span, centre).
type Pieces = Vec<(bool, LayerId, Vec<Pt>)>;
type PVias = Vec<(bool, SpanId, Pt)>;

pub struct PairRouter<'a> {
    pub chk: &'a mut Checker,
    lat: Lattice,
    sig: Vec<LayerId>,
    via_cost: f64,
    turn_cost: f64,
    /// weight of uncoupled length against plain length in the search cost
    wu: f64,
    max_pops: usize,
    keep_ports: usize,
    seg_cache: HashMap<(u32, u8, i8), bool>,
    via_cache: HashMap<(u32, u8, u8, i8), Option<ViaGeo>>,
    pub log: bool,
    /// PCBR_PAIR_DEBUG: net-name substring of the pairs to trace on stderr
    dbg_pat: Option<String>,
    dbg: bool,
    /// lattice nodes the centreline may not enter (set after a realised pair hit its own copper)
    blocked: HashSet<u32>,
    /// via centres of failed emits: a via pair with either via within twice the pair's centre distance of one is
    /// not offered again (blocking lattice nodes alone does not move a via pair whose vias sit off the centreline)
    blocked_vias: Vec<Pt>,
    /// the item of the last failed emit: (layer or 255 for a via, a, b)
    last_bad: Option<(LayerId, Pt, Pt)>,
    /// debug: port candidates rejected by the first run move, by the P legs, by the N legs
    pdbg: [usize; 3],
    /// single-net A*: pop limit per connection, via spans fewest layers first, A* buffers by node count
    sn_pops: usize,
    sn_spans: Vec<SpanId>,
    /// where the time goes (the board's PROF line)
    pub prof: Prof,
    /// single-net A* fallbacks enabled (the second pass)
    allow_astar: bool,
    /// via spans per (top, bottom) layer pair; one via's legality per (span, centre, net, profile), cleared with
    /// `via_cache`
    span_cache: std::cell::RefCell<HashMap<(LayerId, LayerId), Vec<SpanId>>>,
    vleg_cache: std::cell::RefCell<HashMap<(SpanId, i64, i64, NetId, ProfId), bool>>,
    /// via move profile: via_rule s, via legality s, legs s, via pairs reaching the legs
    vprof: std::cell::RefCell<[f64; 4]>,
    /// per pair: pending via moves tested, legal via pairs, searches stopped by the pop cap
    sdiag: [usize; 3],
    /// search switches: weight on the heuristic (PCBR_PAIR_HW, default 2: box set pair_v3, 335 of 476 HT-P pairs
    /// clean against 253 at weight 1; 1 = the exact search of v2), search window margin as a
    /// share of the port span (PCBR_PAIR_MARGIN), turn balance left out of the search key (PCBR_PAIR_NOB=1: one
    /// state per node, heading and run; the best path's balance is carried along)
    hw: f64,
    margin: f64,
    nob: bool,
    /// turn balance saturates at ±BMAX instead of rejecting the turn (PCBR_PAIR_BCLAMP=1; off until its judged run)
    bclamp: bool,
    /// M1: a connection whose coupled search failed is searched again from dogbones at its single-layer pad ends
    /// (on by default since the pair_bridge set; PCBR_PAIR_DOGBONE=0: off)
    dogbone: bool,
    /// P1 (PCBR_PAIR_VTERM=1; off until its run; REVIEW_M5_coupled.md "Changes to pair.rs", P1): where the pad
    /// ports and M1's single dogbone both fail, each single-layer pad end offers up to `P1_SITES` via terminals
    /// (at most 2 per octant around the pads), and one search runs from all their ports and the pad ports, with the
    /// trunk on one layer (`no_midvia`)
    vterm: bool,
    no_midvia: bool,
    /// M1, set per route by run_standalone so that the switch leaves every pair that couples without it as it was:
    /// `dgb_defer` in the first of two passes (a pop-capped connection whose fallback fails comes back with the
    /// full limit: no dogbone for it then), `dgb_allowed` off in the exact retry of a pair already coupled
    dgb_defer: bool,
    dgb_allowed: bool,
    /// (b): single-net stubs to the extra pads of merged terminal nodes (on by default since the pair_bridge set;
    /// PCBR_PAIR_STUBS=0: off)
    stubs_on: bool,
    /// with hw > 1: a pair whose weighted result is not clean is searched again at weight 1 (PCBR_PAIR_HW_RETRY=0: no)
    hw_retry: bool,
    /// skew: accordions on the short track's uncoupled segments before bumps (PCBR_PAIR_ACC=0: bumps only)
    accordion_on: bool,
    /// accordion legs: parallel partner pieces within this many centre distances are checked against the gap
    /// window before the exact measure (PCBR_PAIR_ACC_NEAR, default 1)
    acc_near: f64,
    /// P2 (PCBR_PAIR_P2=1; off until its judged run; design\REVIEW_M5_coupled_B.md §1.2, order P0 → G1 → M1 → P2):
    /// a goal that knows the uncoupled budget and the skew. At the goal the search picks the leg alternatives of both
    /// ports with the least cost (uncoupled length, and the excess of the skew the whole pair is left with: the
    /// escapes' and earlier connections' track skew plus this connection's); a pair left dirty by an out-of-window
    /// coupling is searched once more with those pieces blocked (PCBR_PAIR_P2_GAP=0: not). PCBR_PAIR_P2_REFUSE=1 also
    /// refuses a goal over the budget. The refusal is off within P2: on the 7 HT-P boards it never changed a choice
    /// and cost pops (the priced uncoupled length is about 3 mm over the measure on H42).
    /// Local result over the bridge switches (results\M5\NOTES.md §14): 388 -> 380 clean, 16 lost and 8 gained;
    /// H40 664 -> 1111 s. The priced skew is within 40 µm of the measure, but a connection's turn imbalance (up to
    /// ~1 mm against 0.127 mm on H39) dwarfs what the leg alternatives move, so the bump room decides.
    p2: bool,
    p2_refuse: bool,
    p2_gap: bool,
    /// P2: the connection's budget (limit 0.95 U_max with the refusal, else none; the escapes' and earlier
    /// connections' half-sum uncoupled length (lenP + lenN)/2 − coupled and their track skew lenP − lenN). KiCad's
    /// uncoupled length is max(P, N) − coupled = half-sum + |skew|/2, so a goal is priced with the skew it leaves
    /// over the whole pair.
    u_budget: Option<(f64, f64, f64)>,
    /// P2: pieces (layer, a, b) of out-of-window couplings, blocked for every connection of the pair's re-search
    gap_block: Vec<(LayerId, Pt, Pt)>,
    /// P2 per route: connections where a goal over budget was refused and one within it taken, connections whose
    /// search ended on a refused goal (kept, as without P2), connections whose legs are a port's alternative
    p2_diag: [usize; 3],
    /// D0 counters of the current route (`PairStat::tunerej`)
    tunerej: [usize; 4],
    /// PE1 (ball mode only; None otherwise): the arrays, their site model, the pair being routed
    pe: Option<esc::Pe>,
    /// PE1: the region profile of an escape segment (net, layer, a, b) where it is not the class profile
    pid_over: HashMap<(NetId, LayerId, Pt, Pt), ProfId>,
    /// PE1: an escape search stays in this box (its array's region)
    win: Option<BBox>,
    /// PE1, M3: E2 site vias on S0's VIAMIN padstack (net, span, centre) -> (dia, drill); empty without VIAMIN
    via_pad: HashMap<(NetId, SpanId, Pt), (i64, i64)>,
    /// XSITE (`PCBR_PAIR_ESC_XSITE`, design\ITEM12_DECISION.md step 1): 0 off, 1 exact E2 sites, 2 the labelled arm
    /// `near` (shifted sites whose land lies within the mask web of its own ball too)
    xsite: u8,
    /// XSITE: E2 sites moved off their interstice centre, (net, span, point) -> 1 (land edge at least the mask web
    /// from its own ball) or 2 (closer, `near` only)
    xs_pt: HashMap<(NetId, SpanId, Pt), u8>,
    /// SPLIT (`PCBR_PAIR_ESC_SPLIT=1`, design\ITEM12_DECISION.md step 2): 0 off; the target
    /// (`PCBR_PAIR_ESC_SPLIT_TO`): 1 `exit` (the default), 2 `apron`
    split: u8,
    /// SPLIT: the profile of each kept stub segment (net, layer, a, b)
    split_pid: HashMap<(NetId, LayerId, Pt, Pt), ProfId>,
    /// SPLIT: candidates tried, and their outcomes by reason (`kept`, `legal`, `neck`, and esc_check's)
    split_tried: usize,
    split_why: HashMap<&'static str, usize>,
    /// GATE (`PCBR_PAIR_ESC_GATE=1`, design\ITEM12_DECISION.md step 3b): the coupled pair in one gate, letter `g`;
    /// candidates tried, and their outcomes by reason (as SPLIT's)
    gate: bool,
    gate_tried: usize,
    gate_why: HashMap<&'static str, usize>,
    /// PCBR_PAIR_ESC_LYR=1 (ball mode, count-only): free layers at the gate of each failed escape
    lyr_on: bool,
}

/// Adds the time since its start to slot 2 of the via profile when dropped (the legs of a via move).
struct LegTimer<'a>(&'a std::cell::RefCell<[f64; 4]>, Instant);
impl Drop for LegTimer<'_> {
    fn drop(&mut self) {
        self.0.borrow_mut()[2] += self.1.elapsed().as_secs_f64();
    }
}

/// Time (s) and call counts per phase of the pair router, summed over a board.
#[derive(Default, Clone, Debug)]
pub struct Prof {
    pub ports_s: f64,
    pub search_s: f64,
    pub realise_s: f64,
    pub emit_s: f64,
    pub measure_s: f64,
    pub bumps_s: f64,
    pub uncoupled_s: f64,
    pub astar_s: f64,
    /// run moves: calls, cache misses, time in the legality tests of the misses
    pub run_calls: u64,
    pub run_miss: u64,
    pub run_s: f64,
    pub via_calls: u64,
    pub via_miss: u64,
    pub via_s: f64,
    pub searches: u64,
    pub pops: u64,
    /// PE1: time in `escape_seg` (escapes and their trunks)
    pub esc_s: f64,
    /// wall time of the two passes, and of the retries in them (the exact search, P2's gap re-search)
    pub pass_s: [f64; 2],
    pub retry_s: f64,
}

impl Prof {
    pub fn line(&self) -> String {
        format!(
            "PROF ports_s={:.1} search_s={:.1} (run_s={:.1} run_calls={} run_miss={} via_s={:.1} via_calls={} via_miss={} searches={} pops={}) realise_s={:.1} emit_s={:.1} measure_s={:.1} bumps_s={:.1} uncoupled_s={:.1} astar_s={:.1}\n",
            self.ports_s, self.search_s, self.run_s, self.run_calls, self.run_miss, self.via_s, self.via_calls, self.via_miss, self.searches, self.pops, self.realise_s, self.emit_s, self.measure_s, self.bumps_s, self.uncoupled_s, self.astar_s
        )
    }
    /// Where the wall time went by pass (the report's PROFWALL line)
    pub fn wall_line(&self) -> String {
        format!("PROFWALL pass0_s={:.1} pass1_s={:.1} retry_s={:.1} esc_s={:.1}\n", self.pass_s[0], self.pass_s[1], self.retry_s, self.esc_s)
    }
}

impl<'a> PairRouter<'a> {
    pub fn new(chk: &'a mut Checker) -> PairRouter<'a> {
        let lat = Lattice::for_board(&chk.board);
        let sig = chk.board.signal_layers();
        let env = |k: &str, d: f64| std::env::var(k).ok().and_then(|s| s.parse().ok()).unwrap_or(d);
        let mut sn_spans: Vec<SpanId> = (0..chk.board.spans.len() as SpanId).collect();
        sn_spans.sort_by_key(|&s| (chk.board.spans[s as usize].layers().count_ones(), s));
        PairRouter {
            sn_pops: env("PCBR_PAIR_SN_POPS", 300_000.0) as usize,
            sn_spans,
            prof: Prof::default(),
            allow_astar: true,
            span_cache: Default::default(),
            vleg_cache: Default::default(),
            vprof: Default::default(),
            chk,
            lat,
            sig,
            via_cost: env("PCBR_PAIR_VIA_MM", 2.0) * 1e6,
            turn_cost: env("PCBR_PAIR_TURN_MM", 0.05) * 1e6,
            wu: env("PCBR_PAIR_WU", 2.0),
            max_pops: env("PCBR_PAIR_POPS", 600_000.0) as usize,
            keep_ports: env("PCBR_PAIR_PORTS", 8.0) as usize,
            seg_cache: HashMap::new(),
            via_cache: HashMap::new(),
            log: std::env::var("PCBR_PAIR_LOG").is_ok(),
            dbg_pat: std::env::var("PCBR_PAIR_DEBUG").ok(),
            dbg: false,
            blocked: HashSet::new(),
            blocked_vias: Vec::new(),
            last_bad: None,
            pdbg: [0; 3],
            sdiag: [0; 3],
            hw: env("PCBR_PAIR_HW", 2.0),
            margin: env("PCBR_PAIR_MARGIN", 0.3),
            nob: std::env::var("PCBR_PAIR_NOB").is_ok_and(|s| s == "1"),
            bclamp: std::env::var("PCBR_PAIR_BCLAMP").is_ok_and(|s| s == "1"),
            dogbone: !std::env::var("PCBR_PAIR_DOGBONE").is_ok_and(|s| s == "0"),
            vterm: std::env::var("PCBR_PAIR_VTERM").is_ok_and(|s| s == "1"),
            no_midvia: false,
            dgb_defer: false,
            dgb_allowed: true,
            stubs_on: !std::env::var("PCBR_PAIR_STUBS").is_ok_and(|s| s == "0"),
            hw_retry: !std::env::var("PCBR_PAIR_HW_RETRY").is_ok_and(|s| s == "0"),
            accordion_on: !std::env::var("PCBR_PAIR_ACC").is_ok_and(|s| s == "0"),
            acc_near: env("PCBR_PAIR_ACC_NEAR", 1.0),
            p2: std::env::var("PCBR_PAIR_P2").is_ok_and(|s| s == "1"),
            p2_refuse: std::env::var("PCBR_PAIR_P2_REFUSE").is_ok_and(|s| s == "1"),
            p2_gap: !std::env::var("PCBR_PAIR_P2_GAP").is_ok_and(|s| s == "0"),
            u_budget: None,
            gap_block: Vec::new(),
            p2_diag: [0; 3],
            tunerej: [0; 4],
            pe: None,
            pid_over: HashMap::new(),
            win: None,
            via_pad: HashMap::new(),
            xsite: esc::xsite_mode(),
            xs_pt: HashMap::new(),
            split: if std::env::var("PCBR_PAIR_ESC_SPLIT").is_ok_and(|s| s == "1") {
                if std::env::var("PCBR_PAIR_ESC_SPLIT_TO").is_ok_and(|s| s == "apron") {
                    2
                } else {
                    1
                }
            } else {
                0
            },
            split_pid: HashMap::new(),
            split_tried: 0,
            split_why: HashMap::new(),
            gate: std::env::var("PCBR_PAIR_ESC_GATE").is_ok_and(|s| s == "1"),
            gate_tried: 0,
            gate_why: HashMap::new(),
            lyr_on: std::env::var("PCBR_PAIR_ESC_LYR").is_ok_and(|s| s == "1"),
        }
    }

    pub fn pitch(&self) -> i64 {
        self.lat.pitch
    }

    /// Overhang of the outer mitre vertex past a node, in multiples of v_k.
    fn ext(k: usize, h: i64) -> i64 {
        let e = (TAN225 * h as f64).ceil() + 2.0;
        if k % 2 == 0 {
            e as i64
        } else {
            (e / SQRT2).ceil() as i64
        }
    }

    /// Both offset segments of the run move from `node` along k, each lengthened at both ends by its mitre
    /// overhang, are legal.
    fn run_ok(&mut self, job: &PairJob, node: u32, k: usize, sigma: i64) -> bool {
        let key = (node, k as u8, sigma as i8);
        self.prof.run_calls += 1;
        if let Some(&v) = self.seg_cache.get(&key) {
            return v;
        }
        let t = Instant::now();
        let ok = self.run_ok_eval(job, node, k, sigma);
        self.prof.run_miss += 1;
        self.prof.run_s += t.elapsed().as_secs_f64();
        self.seg_cache.insert(key, ok);
        ok
    }

    fn run_ok_eval(&mut self, job: &PairJob, node: u32, k: usize, sigma: i64) -> bool {
        let l = self.lat.layer_of(node);
        let ok = match job.geo[l as usize] {
            None => false,
            Some(g) => {
                let x = self.lat.node_pos(node);
                let y = add(x, mul(dv(k), self.lat.pitch));
                [(true, job.p, sigma), (false, job.n, -sigma)].iter().all(|&(is_p, net, s)| {
                    let h = g.h(is_p);
                    let o = offv(k, h, s);
                    let e = Self::ext(k, h);
                    let a = sub(add(x, o), mul(dv(k), e));
                    let b = add(add(y, o), mul(dv(k), e));
                    self.chk.segment_static_ok(g.pid(is_p), l, a, b, net) && self.chk.legal_segment(g.pid(is_p), l, a, b, net).is_empty()
                })
            }
        };
        ok
    }

    fn via_ok(&mut self, job: &PairJob, node: u32, k: usize, l2: LayerId, sigma: i64) -> Option<ViaGeo> {
        let key = (node, k as u8, l2, sigma as i8);
        self.prof.via_calls += 1;
        if let Some(v) = self.via_cache.get(&key) {
            return *v;
        }
        let t = Instant::now();
        let r = self.via_geo(job, node, k, l2, sigma);
        self.prof.via_miss += 1;
        self.prof.via_s += t.elapsed().as_secs_f64();
        self.via_cache.insert(key, r);
        r
    }

    /// The four track pieces of a via pair at `a` (layer l1, heading k) onto l2 at `b`: per track, the run piece
    /// J_a → K1 and the 45° leg K1 → via on l1, the leg via → K2 and the run piece K2 → J_b on l2.
    fn via_pieces(job: &PairJob, a: Pt, b: Pt, k: usize, l1: LayerId, l2: LayerId, sigma: i64, vp: Pt, vn: Pt) -> Option<[(bool, [(LayerId, Vec<Pt>); 2]); 2]> {
        let (g1, g2) = (job.geo[l1 as usize]?, job.geo[l2 as usize]?);
        let mut out: Vec<(bool, [(LayerId, Vec<Pt>); 2])> = Vec::new();
        for (is_p, s, vc) in [(true, sigma, vp), (false, -sigma, vn)] {
            let (h1, h2) = (g1.h(is_p), g2.h(is_p));
            let ja = add(a, offv(k, h1, s));
            let jb = add(b, offv(k, h2, s));
            let e_out = rot(k, -s);
            let e_in = rot(k, s);
            let k1 = isect(k, lat(k, ja), e_out, lat(e_out, vc))?;
            let k2 = isect(k, lat(k, jb), e_in, lat(e_in, vc))?;
            // pieces run forward: J_a → K1 along k (or empty), K1 → via along e_out, via → K2 along e_in, K2 → J_b
            for (x, y, want) in [(ja, k1, k), (k1, vc, e_out), (vc, k2, e_in), (k2, jb, k)] {
                if x != y && dir_to(x, y).map(|t| t.0) != Some(want) {
                    return None;
                }
            }
            out.push((is_p, [(l1, vec![ja, k1, vc]), (l2, vec![vc, k2, jb])]));
        }
        let n = out.pop()?;
        let p = out.pop()?;
        Some([p, n])
    }

    fn via_geo(&self, job: &PairJob, node: u32, k: usize, l2: LayerId, sigma: i64) -> Option<ViaGeo> {
        let bd = &self.chk.board;
        let l1 = self.lat.layer_of(node);
        let (g1, g2) = (job.geo[l1 as usize]?, job.geo[l2 as usize]?);
        let a = self.lat.node_pos(node);
        let (lo, hi) = (l1.min(l2), l1.max(l2));
        // spans holding both layers, shortest first (the list per layer pair is cached)
        let spans: Vec<SpanId> = {
            let mut c = self.span_cache.borrow_mut();
            c.entry((lo, hi))
                .or_insert_with(|| {
                    let mut v: Vec<SpanId> = (0..bd.spans.len() as SpanId).filter(|&s| bd.spans[s as usize].top <= lo && bd.spans[s as usize].bot >= hi).collect();
                    v.sort_by_key(|&s| (bd.spans[s as usize].bot - bd.spans[s as usize].top, s));
                    v
                })
                .clone()
        };
        // one via's legality does not depend on the layer the pair goes to (a through span serves every l2):
        // cached per (span, centre, net)
        let via_legal = |span: SpanId, pid: ProfId, p: Pt, net: NetId| -> bool {
            let key = (span, p.x, p.y, net, pid);
            if let Some(&v) = self.vleg_cache.borrow().get(&key) {
                return v;
            }
            let v = self.chk.legal_via(pid, span, p, net).is_empty();
            self.vleg_cache.borrow_mut().insert(key, v);
            v
        };
        for span in spans {
            let t_rule = Instant::now();
            let rr = (self.chk.via_rule(job.p, span, a), self.chk.via_rule(job.n, span, a));
            self.vprof.borrow_mut()[0] += t_rule.elapsed().as_secs_f64();
            let (Some(rp), Some(rn)) = rr else { continue };
            // via to via: copper clearance, hole to hole, and hole clearance (one via's hole to the other's copper;
            // H38: 0.2 mm drill, 0.4 mm pad, hole clearance 0.2 mm -> 0.5 mm, the other two give 0.489 mm)
            let (dia, drill) = (rp.dia.max(rn.dia), rp.drill.max(rn.drill));
            let pv = (dia + rp.clr.max(rn.clr)).max(drill + rp.h2h.max(rn.h2h)).max((dia + drill + 1) / 2 + rp.hclr.max(rn.hclr)) + 4;
            // P0 (review F4): the via centre distance is max(via pitch, track centre distance), ARCH §3.2. With a
            // pitch under 2·h the vias sit inside the track lines, every leg runs inward and `via_pieces` rejects
            // the pair at every node (H43: 178 µm tracks at a 386 µm gap against a 500 µm pitch, vok = 0)
            let hmax = g1.hp.max(g1.hn).max(g2.hp).max(g2.hn);
            let pv = pv.max(2 * hmax);
            let pvh = (pv + 1) / 2;
            let hmin = g1.hp.min(g1.hn).min(g2.hp).min(g2.hn);
            let unit = self.lat.pitch as f64 * if k % 2 == 0 { 1.0 } else { SQRT2 };
            let half = ((pvh - hmin).max(0) as f64 + 4.0) / unit;
            let m = ((2.0 * half).ceil() as u32).max(2);
            let (ix, iy) = self.lat.xy_of(node);
            let (qx, qy) = (ix as i64 + DIRS[k].0 * m as i64, iy as i64 + DIRS[k].1 * m as i64);
            if !self.lat.valid(qx, qy) {
                return None;
            }
            let c2 = add(mul(a, 2), mul(dv(k), m as i64 * self.lat.pitch));
            if c2.x % 2 != 0 || c2.y % 2 != 0 {
                continue;
            }
            let c = Pt::new(c2.x / 2, c2.y / 2);
            let (vp, vn) = (add(c, offv(k, pvh, sigma)), add(c, offv(k, pvh, -sigma)));
            let t_v = Instant::now();
            let vl = via_legal(span, g1.pid_p, vp, job.p) && via_legal(span, g1.pid_n, vn, job.n);
            self.vprof.borrow_mut()[1] += t_v.elapsed().as_secs_f64();
            if !vl {
                continue;
            }
            self.vprof.borrow_mut()[3] += 1.0;
            let t_l = Instant::now();
            let _legs_timer = LegTimer(&self.vprof, t_l);
            let b = add(a, mul(dv(k), m as i64 * self.lat.pitch));
            let Some(pcs) = Self::via_pieces(job, a, b, k, l1, l2, sigma, vp, vn) else { continue };
            let mut ok = true;
            'outer: for (is_p, legs) in &pcs {
                let net = if *is_p { job.p } else { job.n };
                for (l, pts) in legs {
                    let g = job.geo[*l as usize]?;
                    for w in pts.windows(2) {
                        if w[0] != w[1] && !self.chk.legal_segment(g.pid(*is_p), *l, w[0], w[1], net).is_empty() {
                            ok = false;
                            break 'outer;
                        }
                    }
                }
            }
            if ok {
                return Some(ViaGeo { span, vp, vn, m });
            }
        }
        None
    }

    /// Candidate ports at one end: the best `keep` by score.
    fn ports(&mut self, job: &PairJob, tp: &Term, tn: &Term, keep: usize) -> Vec<Port> {
        // PE1: an exit's only port is the zero-leg class port of its heading and side
        if tp.dir.is_some() && tn.dir.is_some() {
            return self.dir_port(job, tp, tn).into_iter().collect();
        }
        let mid = Pt::new((tp.pt.x + tn.pt.x) / 2, (tp.pt.y + tn.pt.y) / 2);
        let unc = job.rules.unc_max.unwrap_or(5_000_000);
        let rmax = (unc / 2 - 300_000).clamp(400_000, 3_000_000) as f64;
        let p = self.lat.pitch;
        let layers: Vec<LayerId> = self.sig.iter().copied().filter(|&l| tp.layers & tn.layers & layer_bit(l) != 0 && job.geo[l as usize].is_some()).collect();
        let smax = layers.iter().map(|&l| job.geo[l as usize].unwrap().s()).max().unwrap_or(0) as f64;
        let mut out: Vec<Port> = Vec::new();
        let r = (rmax / p as f64).ceil() as i64 + 1;
        let (cx, cy) = (self.lat.floor_ix(mid.x), self.lat.floor_iy(mid.y));
        let mut cand: Vec<(f64, i64, i64)> = Vec::new();
        for iy in cy - r..=cy + r + 1 {
            for ix in cx - r..=cx + r + 1 {
                if !self.lat.valid(ix, iy) {
                    continue;
                }
                let dd = dlen(self.lat.pos(ix as u32, iy as u32), mid);
                if dd <= rmax {
                    cand.push((dd, ix, iy));
                }
            }
        }
        cand.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
        // a port's U is at least its distance from the midpoint less the offset, so stop once that exceeds the
        // keep-th best score
        let mut kth = f64::MAX;
        for (ci, &(dd, ix, iy)) in cand.iter().enumerate() {
            if dd - smax > kth {
                break;
            }
            for &l in &layers {
                let g = job.geo[l as usize].unwrap();
                let node = self.lat.node(l, ix as u32, iy as u32);
                let m = self.lat.node_pos(node);
                for d in 0..8 {
                    let v = dv(d);
                    let away = (m.x - mid.x) as i128 * v.x as i128 + (m.y - mid.y) as i128 * v.y as i128;
                    if away < 0 {
                        continue;
                    }
                    let (lp, ln) = (lat(d, sub(tp.pt, m)), lat(d, sub(tn.pt, m)));
                    let sigmas: &[i64] = if lp > ln {
                        &[1]
                    } else if lp < ln {
                        &[-1]
                    } else {
                        &[1, -1]
                    };
                    for &sigma in sigmas {
                        if let Some(pt) = self.port_at(tp, tn, job, l, node, d, sigma, &g, kth) {
                            out.push(pt);
                        }
                    }
                }
            }
            if out.len() >= keep && (ci % 16 == 0 || ci + 1 == cand.len()) {
                out.sort_by(|a, b| a.score.partial_cmp(&b.score).unwrap());
                kth = out[keep - 1].score;
            }
        }
        out.sort_by(|a, b| a.score.partial_cmp(&b.score).unwrap());
        let mut seen = HashSet::new();
        out.retain(|x| seen.insert((x.node, x.d, x.sigma)));
        out.truncate(keep);
        out
    }

    #[allow(clippy::too_many_arguments)]
    fn port_at(&mut self, tp: &Term, tn: &Term, job: &PairJob, l: LayerId, node: u32, d: usize, sigma: i64, g: &Geo, kth: f64) -> Option<Port> {
        let m = self.lat.node_pos(node);
        let jp = add(m, offv(d, g.hp, sigma));
        let jn = add(m, offv(d, g.hn, -sigma));
        let sp = leg_shapes(tp.pt, jp, d);
        let sn = leg_shapes(tn.pt, jn, d);
        let (lp0, ln0) = (plen(sp.first()?), plen(sn.first()?));
        if lp0.max(ln0) > kth {
            return None;
        }
        if !self.run_ok(job, node, d, sigma) {
            self.pdbg[0] += 1;
            return None;
        }
        let run = |j: Pt| (j, add(j, mul(dv(d), 2_000_000 / if d % 2 == 0 { 1 } else { 2 })), None);
        let (rp, rn) = (run(jp), run(jn));
        let clr = self.chk.board.profiles[g.pid_p as usize].clr.max(self.chk.board.profiles[g.pid_n as usize].clr);
        let mut legs_p: Vec<Vec<Pt>> = Vec::new();
        for shape in sp.into_iter().take(6) {
            let pp: Vec<(Pt, Pt, Option<PadId>)> = shape.windows(2).map(|w| (w[0], w[1], tp.pad)).collect();
            if coupling_ok(&self.chk.board, g, l, &pp, &[rn]) && shape.windows(2).all(|w| self.chk.legal_segment(g.pid_p, l, w[0], w[1], job.p).is_empty()) {
                legs_p.push(shape);
            }
        }
        let mut legs_n: Vec<Vec<Pt>> = Vec::new();
        for shape in sn.into_iter().take(6) {
            let nn: Vec<(Pt, Pt, Option<PadId>)> = shape.windows(2).map(|w| (w[0], w[1], tn.pad)).collect();
            if coupling_ok(&self.chk.board, g, l, &[rp], &nn) && shape.windows(2).all(|w| self.chk.legal_segment(g.pid_n, l, w[0], w[1], job.n).is_empty()) {
                legs_n.push(shape);
            }
        }
        if legs_p.is_empty() {
            self.pdbg[1] += 1;
        }
        if legs_n.is_empty() {
            self.pdbg[2] += 1;
        }
        let mut best: Option<Port> = None;
        let mut alts: Vec<(f64, usize, usize, f64, f64)> = Vec::new();
        for (ip, lp) in legs_p.iter().enumerate() {
            for (inn, ln) in legs_n.iter().enumerate() {
                let pp: Vec<(Pt, Pt, Option<PadId>)> = lp.windows(2).map(|w| (w[0], w[1], tp.pad)).collect();
                let nn: Vec<(Pt, Pt, Option<PadId>)> = ln.windows(2).map(|w| (w[0], w[1], tn.pad)).collect();
                if !coupling_ok(&self.chk.board, g, l, &pp, &nn) {
                    continue;
                }
                // P leg against N leg: clearance
                let mut clear = true;
                'c: for w in lp.windows(2) {
                    let a = Shape::Capsule { a: w[0], b: w[1], r: (g.wp + 1) / 2 };
                    for u in ln.windows(2) {
                        let c = Shape::Capsule { a: u[0], b: u[1], r: (g.wn + 1) / 2 };
                        if !shape_ge(&a, &c, clr) {
                            clear = false;
                            break 'c;
                        }
                    }
                }
                if !clear {
                    continue;
                }
                let (a, b) = (plen(lp), plen(ln));
                let u = a.max(b);
                let skew = a - b;
                let score = u + 0.5 * skew.abs();
                if self.p2 {
                    alts.push((score, ip, inn, u, skew));
                }
                if best.as_ref().map_or(true, |x| score < x.score) {
                    best = Some(Port { node, d, sigma, leg_p: lp.clone(), leg_n: ln.clone(), u, skew, score, alts: Vec::new(), vt: 0, g0: 0.0 });
                }
            }
        }
        if let Some(bp) = best.as_mut() {
            if self.p2 {
                // best score first (ties as the loop met them: the port's own legs), then distinct skews (10 µm)
                alts.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap());
                let mut seen: Vec<i64> = Vec::new();
                bp.alts.push((bp.leg_p.clone(), bp.leg_n.clone(), bp.u, bp.skew));
                seen.push((bp.skew / 10_000.0).round() as i64);
                for &(_, ip, inn, u, skew) in &alts {
                    if bp.alts.len() >= P2_ALTS {
                        break;
                    }
                    let k = (skew / 10_000.0).round() as i64;
                    if seen.contains(&k) {
                        continue;
                    }
                    seen.push(k);
                    bp.alts.push((legs_p[ip].clone(), legs_n[inn].clone(), u, skew));
                }
            }
        }
        best
    }

    /// Centreline A* from the ports of end 0 to those of end 1 for one side of P. Returns the state chain
    /// (node, heading), the source / target indices into the side-filtered port lists, the cost, the indices of the
    /// source's and the target's leg alternatives (P2; 0 = the port's own legs) and the pops.
    #[allow(clippy::type_complexity)]
    fn search(&mut self, job: &PairJob, src: &[&Port], tgt: &[&Port], sigma: i64) -> (Option<(Vec<(u32, usize)>, usize, usize, f64, usize, usize)>, usize) {
        if src.is_empty() || tgt.is_empty() {
            return (None, 0);
        }
        let p = self.lat.pitch;
        let tol = job.rules.skew_max.map_or(f64::MAX / 8.0, |t| t as f64);
        let mut bb = BBox::EMPTY;
        for x in src.iter().chain(tgt.iter()) {
            bb.add_pt(self.lat.node_pos(x.node));
        }
        let span = ((bb.x1 - bb.x0).max(bb.y1 - bb.y0)) as f64;
        let margin = (2_000_000.0f64).max(self.margin * span) as i64;
        let (hw, nob) = (self.hw, self.nob);
        let kb = |b: i32| if nob { 0 } else { b };
        let (mut wx0, mut wy0) = (self.lat.floor_ix(bb.x0 - margin), self.lat.floor_iy(bb.y0 - margin));
        let (mut wx1, mut wy1) = (self.lat.floor_ix(bb.x1 + margin) + 1, self.lat.floor_iy(bb.y1 + margin) + 1);
        // PE1: an escape search stays in its array's region
        if let Some(w) = self.win {
            wx0 = wx0.max(self.lat.floor_ix(w.x0) + 1);
            wy0 = wy0.max(self.lat.floor_iy(w.y0) + 1);
            wx1 = wx1.min(self.lat.floor_ix(w.x1));
            wy1 = wy1.min(self.lat.floor_iy(w.y1));
        }
        let rmin = |me: &Self, l: LayerId, k: usize| -> usize {
            let g = job.geo[l as usize].unwrap();
            let unit = me.lat.pitch as f64 * if k % 2 == 0 { 1.0 } else { SQRT2 };
            ((g.s() as f64 * 0.5 / unit).ceil() as usize).clamp(1, 12)
        };
        let targets: HashMap<(u32, usize), Vec<usize>> = {
            let mut m: HashMap<(u32, usize), Vec<usize>> = HashMap::new();
            for (i, t) in tgt.iter().enumerate() {
                m.entry((t.node, (t.d + 4) % 8)).or_default().push(i);
            }
            m
        };
        let tnodes: Vec<(i64, i64)> = tgt
            .iter()
            .map(|t| {
                let (x, y) = self.lat.xy_of(t.node);
                (x as i64, y as i64)
            })
            .collect();
        let hfun = |me: &Self, node: u32| -> f64 {
            let (x, y) = me.lat.xy_of(node);
            let mut best = f64::MAX;
            for &(tx, ty) in &tnodes {
                let (dx, dy) = ((tx - x as i64).abs(), (ty - y as i64).abs());
                let (a, b) = if dx > dy { (dx, dy) } else { (dy, dx) };
                best = best.min((a as f64 + (SQRT2 - 1.0) * b as f64) * p as f64);
            }
            best
        };
        let s_nm = job.geo.iter().flatten().map(|g| g.s()).max().unwrap_or(0) as f64;
        let cs = 2.0 * TAN225 * s_nm;
        let mut recs: HashMap<u64, Rec> = HashMap::new();
        let mut heap: BinaryHeap<(Reverse<u64>, u64)> = BinaryHeap::new();
        for (i, s) in src.iter().enumerate() {
            let k = skey(s.node, 0, s.d, 0);
            let g = self.wu * s.u + s.g0;
            let e = recs.entry(k).or_insert(Rec { g: f64::MAX, par: NOPAR, src: 0, closed: false, b: 0, u: 0.0 });
            if g < e.g {
                *e = Rec { g, par: NOPAR, src: i as u8, closed: false, b: 0, u: s.u };
                heap.push((Reverse((g + hw * hfun(self, s.node)).to_bits()), k));
            }
        }
        // (cost, state, target, source alternative, target alternative, uncoupled length as priced)
        let mut sink: Option<(f64, u64, usize, usize, usize, f64)> = None;
        // P2: the cheapest goal refused for the budget, taken when no goal within it is found
        let mut refused: Option<(f64, u64, usize, usize, usize, f64)> = None;
        let mut refused_pops = 0usize;
        // P2: (limit, half-sum uncoupled so far, track skew so far); the limit is infinite without the refusal
        let budget = if self.p2 { self.u_budget } else { None };
        let us = budget.map_or(0.0, |b| b.2);
        let mut pops = 0usize;
        // via moves are evaluated lazily: a pending entry (parent state, layer) goes on the heap at a lower bound of
        // its cost and the via pair is tested only when it comes up (most never do)
        let mut pend: Vec<(u64, LayerId)> = Vec::new();
        while let Some((Reverse(fb), key)) = heap.pop() {
            if key == SINK {
                break;
            }
            let f = f64::from_bits(fb);
            if sink.is_some_and(|(sg, ..)| f >= sg) {
                break;
            }
            // P2: after a refused goal the search goes on for as many pops again (at least 20 000), then takes it
            if sink.is_none() && refused.is_some() && pops > 2 * refused_pops + 20_000 {
                break;
            }
            if key & PEND_BIT != 0 {
                let (from, l2) = pend[(key & !PEND_BIT) as usize];
                let rf = recs[&from];
                let (node, _, d, _) = unkey(from);
                let b = rf.b as i32;
                self.sdiag[0] += 1;
                let Some(vg) = self.via_ok(job, node, d, l2, sigma) else { continue };
                self.sdiag[1] += 1;
                let (x, y) = self.lat.xy_of(node);
                let (qx, qy) = (x as i64 + DIRS[d].0 * vg.m as i64, y as i64 + DIRS[d].1 * vg.m as i64);
                if qx < wx0 || qy < wy0 || qx > wx1 || qy > wy1 {
                    continue;
                }
                let q = self.lat.node(l2, qx as u32, qy as u32);
                if self.blocked.contains(&q) || self.blocked.contains(&self.lat.on_layer(node, l2)) {
                    continue;
                }
                if !self.blocked_vias.is_empty() && self.blocked_vias.iter().any(|&bv| dlen(bv, vg.vp).min(dlen(bv, vg.vn)) < 2.0 * s_nm) {
                    continue;
                }
                let nk = skey(q, kb(b), d, 0);
                let step = vg.m as f64 * p as f64 * if d % 2 == 0 { 1.0 } else { SQRT2 };
                let pv = dlen(vg.vp, vg.vn);
                let du = (pv - s_nm).max(0.0) * SQRT2;
                let ng = rf.g + step + self.via_cost + self.wu * du;
                if recs.get(&nk).is_some_and(|r| r.closed || r.g <= ng) {
                    continue;
                }
                recs.insert(nk, Rec { g: ng, par: from, src: rf.src, closed: false, b: b as i8, u: rf.u + du });
                heap.push((Reverse((ng + hw * hfun(self, q)).to_bits()), nk));
                continue;
            }
            let rc = recs[&key];
            if rc.closed {
                continue;
            }
            recs.get_mut(&key).unwrap().closed = true;
            pops += 1;
            if pops > self.max_pops {
                self.sdiag[2] += 1;
                break;
            }
            let (node, _, d, run) = unkey(key);
            let b = rc.b as i32;
            let l = self.lat.layer_of(node);
            if run >= 1 {
                if let Some(tis) = targets.get(&(node, d)) {
                    for &ti in tis {
                        let t = tgt[ti];
                        let s = src[rc.src as usize];
                        if !self.p2 {
                            let s_tot = s.skew + t.skew + sigma as f64 * cs * b as f64;
                            let excess = (s_tot.abs() - 0.5 * tol).max(0.0);
                            let tg = rc.g + self.wu * (t.u + BUMP_RATE * excess) + t.g0;
                            if sink.map_or(true, |(sg, ..)| tg < sg) {
                                sink = Some((tg, key, ti, 0, 0, rc.u + t.u));
                                heap.push((Reverse(tg.to_bits()), SINK));
                            }
                            continue;
                        }
                        // P2: every pair of leg alternatives of the two ports; the cheapest within the budget is a
                        // goal, the cheapest over it is kept aside
                        let (g0, u0) = (rc.g - self.wu * s.u, rc.u - s.u);
                        for (ai, a) in s.alts.iter().enumerate() {
                            for (aj, z) in t.alts.iter().enumerate() {
                                // the skew the whole pair is left with: escapes and earlier connections, then this one
                                let s_tot = us + a.3 + z.3 + sigma as f64 * cs * b as f64;
                                let excess = (s_tot.abs() - 0.5 * tol).max(0.0);
                                let tg = g0 + self.wu * (a.2 + z.2 + BUMP_RATE * excess) + t.g0;
                                // the pair's uncoupled length after this goal: half-sums (a port's u less half its
                                // skew) plus half the skew left over the whole pair
                                let est = budget.map(|(_, uh, _)| uh + u0 + (a.2 - 0.5 * a.3.abs()) + (z.2 - 0.5 * z.3.abs()) + 0.5 * s_tot.abs());
                                if let (Some((lim, ..)), Some(e)) = (budget, est) {
                                    if e > lim {
                                        if refused.map_or(true, |(rg, ..)| tg < rg) {
                                            if refused.is_none() {
                                                refused_pops = pops;
                                            }
                                            refused = Some((tg, key, ti, ai, aj, e));
                                        }
                                        continue;
                                    }
                                }
                                if sink.map_or(true, |(sg, ..)| tg < sg) {
                                    sink = Some((tg, key, ti, ai, aj, est.unwrap_or(u0 + a.2 + z.2)));
                                    heap.push((Reverse(tg.to_bits()), SINK));
                                }
                            }
                        }
                    }
                }
            }
            let (x, y) = self.lat.xy_of(node);
            let rm = rmin(self, l, d);
            for (nd, db) in [(d, 0i32), (rot(d, 1), 1), (rot(d, -1), -1)] {
                if db != 0 && run < rm {
                    continue;
                }
                // BMAX bounds the state, not the path: the balance saturates (the skew price then underestimates a
                // path that winds more than 180°; the realised skew is measured). Rejecting the turn instead forced
                // 315° loops the other way round, whose closing leg crosses the pair's own run (H37 USRIO_3/2/12/11:
                // a U-turn off the source port uses b = -4, the target heading needs one more left turn; cfail=emit).
                // PCBR_PAIR_BCLAMP=1: saturate; default for now: reject, as before
                let nb = b + db;
                if nb.abs() > BMAX && !self.bclamp {
                    continue;
                }
                let nb = nb.clamp(-BMAX, BMAX);
                let (qx, qy) = (x as i64 + DIRS[nd].0, y as i64 + DIRS[nd].1);
                if qx < wx0 || qy < wy0 || qx > wx1 || qy > wy1 || !self.lat.valid(qx, qy) {
                    continue;
                }
                let q = self.lat.node(l, qx as u32, qy as u32);
                if self.blocked.contains(&q) {
                    continue;
                }
                let nrun = if db != 0 { 0 } else { (run + 1).min(rmin(self, l, nd)) };
                let nk = skey(q, kb(nb), nd, nrun);
                let step = p as f64 * if nd % 2 == 0 { 1.0 } else { SQRT2 };
                let ng = rc.g + step + if db != 0 { self.turn_cost + self.wu * TAN225 * s_nm } else { 0.0 };
                if recs.get(&nk).is_some_and(|r| r.closed || r.g <= ng) {
                    continue;
                }
                if !self.run_ok(job, node, nd, sigma) {
                    continue;
                }
                let nu = rc.u + if db != 0 { TAN225 * s_nm } else { 0.0 };
                recs.insert(nk, Rec { g: ng, par: key, src: rc.src, closed: false, b: nb as i8, u: nu });
                heap.push((Reverse((ng + hw * hfun(self, q)).to_bits()), nk));
            }
            // P1's via-terminal search keeps the trunk on one layer: no via moves
            if run >= rm && !self.no_midvia {
                // lower bound of a via move: at least two steps along d plus the via cost; h at the node itself
                // (the landing node is at most m steps on, h drops by at most that step)
                let step2 = 2.0 * p as f64 * if d % 2 == 0 { 1.0 } else { SQRT2 };
                let lb = rc.g + step2 + self.via_cost;
                let hb = (hfun(self, node) - step2.max(0.0)).max(0.0);
                for li in 0..self.sig.len() {
                    let l2 = self.sig[li];
                    if l2 == l || job.geo[l2 as usize].is_none() {
                        continue;
                    }
                    pend.push((key, l2));
                    heap.push((Reverse((lb + hw * hb).to_bits()), PEND_BIT | (pend.len() - 1) as u64));
                }
            }
        }
        match (sink, refused) {
            // a goal over budget would have won: the refusal acted
            (Some(s), Some(r)) if r.0 < s.0 => self.p2_diag[0] += 1,
            (None, Some(_)) => self.p2_diag[1] += 1,
            _ => {}
        }
        if self.dbg && self.p2 {
            eprintln!("  p2 search: budget {:?}, goal u {:?}, refused u {:?}, pops {} (first refusal at {})", self.u_budget, sink.map(|x| x.5), refused.map(|x| x.5), pops, refused_pops);
        }
        let Some((cost, last, ti, ai, aj, _)) = sink.or(refused) else { return (None, pops) };
        if self.dbg && self.p2 {
            let rl = recs[&last];
            let (s, t) = (src[rl.src as usize], tgt[ti]);
            let turn = sigma as f64 * cs * rl.b as f64;
            eprintln!(
                "  p2 goal: alts {}/{}, skew priced {:.0} (own legs {:.0}; so far {:.0}, legs {:.0} + {:.0}, turns {:.0}), tol {:.0}",
                ai, aj, us + s.alts[ai].3 + t.alts[aj].3 + turn, us + s.skew + t.skew + turn, us, s.alts[ai].3, t.alts[aj].3, turn, tol
            );
        }
        let mut chain = Vec::new();
        let mut k = last;
        let mut srci = 0;
        while k != NOPAR {
            let (node, _, d, _) = unkey(k);
            chain.push((node, d));
            let r = recs[&k];
            if r.par == NOPAR {
                srci = r.src as usize;
            }
            k = r.par;
        }
        chain.reverse();
        (Some((chain, srci, ti, cost, ai, aj)), pops)
    }

    /// P and N copper of a centreline chain between two ports.
    fn realise(&mut self, job: &PairJob, chain: &[(u32, usize)], sp: &Port, tp: &Port, sigma: i64) -> Option<(Pieces, PVias)> {
        struct Run {
            layer: LayerId,
            /// centreline nodes where a heading starts, with that heading
            verts: Vec<(Pt, usize)>,
            end: Pt,
        }
        let mut runs: Vec<Run> = Vec::new();
        let mut vias: Vec<ViaGeo> = Vec::new();
        let (n0, d0) = chain[0];
        let mut cur = Run { layer: self.lat.layer_of(n0), verts: vec![(self.lat.node_pos(n0), d0)], end: self.lat.node_pos(n0) };
        for i in 1..chain.len() {
            let (na, _) = chain[i - 1];
            let (nb, db) = chain[i];
            let (la, lb) = (self.lat.layer_of(na), self.lat.layer_of(nb));
            if la != lb {
                let vg = self.via_ok(job, na, db, lb, sigma)?;
                cur.end = self.lat.node_pos(na);
                runs.push(cur);
                vias.push(vg);
                cur = Run { layer: lb, verts: vec![(self.lat.node_pos(nb), db)], end: self.lat.node_pos(nb) };
                continue;
            }
            if db != cur.verts.last().unwrap().1 {
                cur.verts.push((self.lat.node_pos(na), db));
            }
            cur.end = self.lat.node_pos(nb);
        }
        runs.push(cur);
        let mut pieces: Pieces = Vec::new();
        let mut vout: PVias = Vec::new();
        for (is_p, s) in [(true, sigma), (false, -sigma)] {
            let mut prev_via: Option<Pt> = None;
            for (ri, run) in runs.iter().enumerate() {
                let g = job.geo[run.layer as usize]?;
                let h = g.h(is_p);
                let line = |c: Pt, k: usize| lat(k, c) + s as i128 * kmag(k, h) as i128;
                let mut pts: Vec<Pt> = Vec::new();
                let k0 = run.verts[0].1;
                if ri == 0 {
                    pts.extend_from_slice(if is_p { &sp.leg_p } else { &sp.leg_n });
                    let j = add(run.verts[0].0, offv(k0, h, s));
                    if pts.last() != Some(&j) {
                        pts.push(j);
                    }
                } else {
                    let vc = prev_via?;
                    pts.push(vc);
                    let e = rot(k0, s);
                    pts.push(isect(k0, line(run.verts[0].0, k0), e, lat(e, vc))?);
                }
                for w in run.verts.windows(2) {
                    let (_, k1) = w[0];
                    let (c1, k2) = w[1];
                    pts.push(isect(k1, line(c1, k1), k2, line(c1, k2))?);
                }
                let kl = run.verts.last().unwrap().1;
                if ri + 1 < runs.len() {
                    let vg = vias[ri];
                    let vc = if is_p { vg.vp } else { vg.vn };
                    let e = rot(kl, -s);
                    pts.push(isect(kl, line(run.end, kl), e, lat(e, vc))?);
                    pts.push(vc);
                    vout.push((is_p, vg.span, vc));
                    prev_via = Some(vc);
                } else {
                    pts.push(add(run.end, offv(kl, h, s)));
                    for &q in (if is_p { &tp.leg_p } else { &tp.leg_n }).iter().rev() {
                        if pts.last() != Some(&q) {
                            pts.push(q);
                        }
                    }
                }
                let pts = simplify(&pts);
                let mut prev: Option<usize> = None;
                for w in pts.windows(2) {
                    let (k, _) = dir_to(w[0], w[1])?;
                    if prev.is_some_and(|pk| turn(pk, k).abs() > 2) {
                        return None;
                    }
                    prev = Some(k);
                }
                pieces.push((is_p, run.layer, pts));
            }
        }
        Some((pieces, vout))
    }

    /// Commit pieces and vias to the checker; None (nothing kept) when any item conflicts with anything.
    fn emit(&mut self, job: &PairJob, pieces: &[(bool, LayerId, Vec<Pt>)], vias: &[(bool, SpanId, Pt)]) -> Option<Emitted> {
        let t = Instant::now();
        let r = self.emit_inner(job, pieces, vias);
        self.prof.emit_s += t.elapsed().as_secs_f64();
        r
    }

    fn emit_inner(&mut self, job: &PairJob, pieces: &[(bool, LayerId, Vec<Pt>)], vias: &[(bool, SpanId, Pt)]) -> Option<Emitted> {
        let mut em = Emitted::default();
        let mut fail = false;
        for (is_p, l, pts) in pieces {
            let Some(g) = job.geo[*l as usize] else {
                fail = true;
                break;
            };
            let net = if *is_p { job.p } else { job.n };
            let pid0 = g.pid(*is_p);
            for w in pts.windows(2) {
                if w[0] == w[1] {
                    continue;
                }
                // PE1: an escape segment keeps its region profile
                let pid = if self.pid_over.is_empty() { pid0 } else { self.pid_over.get(&(net, *l, w[0], w[1])).copied().unwrap_or(pid0) };
                em.ids.push(self.chk.add_segment(pid, *l, w[0], w[1], net, "-"));
                em.tracks.push(Track { net, layer: *l, pid: pid as i32, width: self.chk.board.profiles[pid as usize].width, flags: "-".into(), a: w[0], b: w[1] });
            }
        }
        if !fail {
            for &(is_p, span, p) in vias {
                let net = if is_p { job.p } else { job.n };
                let Some(r) = self.chk.via_rule(net, span, p).cloned() else {
                    fail = true;
                    break;
                };
                // PE1, M3: an E2 site via keeps its VIAMIN padstack
                let (dia, drill) = self.via_pad.get(&(net, span, p)).copied().unwrap_or((r.dia, r.drill));
                match self.via_add(span, p, net) {
                    Some(id) => {
                        em.vids.push(id);
                        em.vias.push(Via { net, span, p, dia, drill, flags: "-".into() });
                    }
                    None => {
                        fail = true;
                        break;
                    }
                }
            }
        }
        if !fail {
            for t in &em.tracks {
                let c = self.chk.legal_segment(t.pid as ProfId, t.layer, t.a, t.b, t.net);
                if !c.is_empty() {
                    if self.dbg {
                        let geo = match c[0] {
                            crate::check::Conflict::Routed(id, _) => self.chk.routed.get(id).map(|it| format!("{:?} {}", it.geom, it.flags)),
                            _ => None,
                        };
                        eprintln!("  emit: T net {} L{} {:?}-{:?}: {:?} {:?} {:?}", t.net, t.layer, (t.a.x, t.a.y), (t.b.x, t.b.y), c[0], self.conflict_net(&c[0]), geo);
                    }
                    self.last_bad = Some((t.layer, t.a, t.b));
                    fail = true;
                    break;
                }
            }
        }
        if !fail {
            for v in &em.vias {
                let c = self.via_legal(v.span, v.p, v.net);
                if !c.is_empty() {
                    if self.dbg {
                        let geo = match c[0] {
                            crate::check::Conflict::Routed(id, _) => self.chk.routed.get(id).map(|it| format!("{:?}", it.geom)),
                            _ => None,
                        };
                        eprintln!("  emit: V net {} {:?}: {:?} {:?} {:?}", v.net, (v.p.x, v.p.y), c[0], self.conflict_net(&c[0]), geo);
                    }
                    self.last_bad = Some((255, v.p, v.p));
                    fail = true;
                    break;
                }
            }
        }
        if fail {
            if self.dbg && std::env::var("PCBR_PAIR_DEBUG_PIECES").is_ok() {
                for (is_p, l, pts) in pieces {
                    eprintln!("  emit piece {} L{} {:?}", if *is_p { "P" } else { "N" }, l, pts.iter().map(|p| (p.x, p.y)).collect::<Vec<_>>());
                }
                for (is_p, span, p) in vias {
                    eprintln!("  emit via {} span {} {:?}", if *is_p { "P" } else { "N" }, span, (p.x, p.y));
                }
            }
            self.unemit(&em);
            return None;
        }
        Some(em)
    }

    /// (net, net name) of the item a conflict names (debug output).
    fn conflict_net(&self, c: &crate::check::Conflict) -> Option<(NetId, String)> {
        use crate::check::Conflict as C;
        let net = match *c {
            C::Static(s, _) => self.chk.board.statics[s as usize].net,
            C::Routed(id, _) => self.chk.routed.get(id)?.net,
            C::Rule(_) => return None,
        };
        Some((net, self.chk.board.nets.get(net as usize).map_or(String::new(), |n| n.name.clone())))
    }

    fn unemit(&mut self, em: &Emitted) {
        for &id in em.ids.iter().chain(em.vids.iter()) {
            self.chk.remove(id);
        }
    }

    /// The same copper again after `unemit` (it was legal then and nothing was added since): new checker ids.
    fn reemit(&mut self, em: &Emitted) -> Emitted {
        let mut out = Emitted {
            tracks: em.tracks.clone(),
            vias: em.vias.clone(),
            pieces: em.pieces.clone(),
            pvias: em.pvias.clone(),
            sides: em.sides.clone(),
            stub_p: em.stub_p.clone(),
            stub_v: em.stub_v.clone(),
            ..Default::default()
        };
        for t in &em.tracks {
            out.ids.push(self.chk.add_segment(t.pid as ProfId, t.layer, t.a, t.b, t.net, "-"));
        }
        for v in &em.vias {
            if let Some(id) = self.via_add(v.span, v.p, v.net) {
                out.vids.push(id);
            }
        }
        out
    }

    /// A via of the pair router: the VIARULE padstack, or the VIAMIN padstack of a PE1 E2 site (`via_pad`).
    fn via_add(&mut self, span: SpanId, p: Pt, net: NetId) -> Option<ItemId> {
        match self.via_pad.get(&(net, span, p)) {
            None => self.chk.add_via(span, p, net, "-"),
            Some(&(dia, drill)) => self.chk.add_via_pad(span, p, net, dia, drill, "-"),
        }
    }

    /// The conflicts of a via as `via_add` places it.
    fn via_legal(&self, span: SpanId, p: Pt, net: NetId) -> Vec<crate::check::Conflict> {
        match self.via_pad.get(&(net, span, p)) {
            None => self.chk.legal_via(0, span, p, net),
            Some(&(dia, drill)) => self.chk.legal_via_pad(span, p, net, dia, drill),
        }
    }

    /// KiCad's diff-pair figures of the emitted copper plus the pair's fixed escapes: (uncoupled with the per-layer
    /// gap window, coupled pieces outside the window, skew P − N, length P).
    fn measure(&mut self, job: &PairJob, em: &Emitted, human: &Routes, esc_ids: &HashMap<usize, ItemId>) -> (i64, usize, i64, i64) {
        let t = Instant::now();
        let r = self.measure_inner(job, em, human, esc_ids);
        self.prof.measure_s += t.elapsed().as_secs_f64();
        r
    }

    fn measure_inner(&self, job: &PairJob, em: &Emitted, human: &Routes, esc_ids: &HashMap<usize, ItemId>) -> (i64, usize, i64, i64) {
        let mut r = Routes::new(self.chk.board.hash, "pair");
        let mut ids: Vec<ItemId> = Vec::new();
        for &ti in &job.esc_t {
            r.tracks.push(human.tracks[ti].clone());
            ids.push(esc_ids[&ti]);
        }
        for (t, &id) in em.tracks.iter().zip(&em.ids) {
            r.tracks.push(t.clone());
            ids.push(id);
        }
        for &vi in &job.esc_v {
            r.vias.push(human.vias[vi].clone());
        }
        r.vias.extend(em.vias.iter().cloned());
        let eps = self.chk.board.rules.kicad_eps;
        let d = length::diff_pair(&*self.chk, &r, &ids, job.p, job.n, None, eps);
        let in_win = |c: &length::DpCoupled| {
            let (lo, _, hi) = job.rules.gap[c.layer as usize];
            !(lo.is_some_and(|m| c.gap < m - eps) || hi.is_some_and(|m| c.gap > m + eps))
        };
        let coupled: i64 = d.coupled.iter().filter(|c| in_win(c)).map(|c| c.len_n).sum();
        let bad = d.coupled.iter().filter(|c| !in_win(c)).count();
        let lens = length::drc_net_lengths(&self.chk.board, &r);
        let (lp, ln) = (lens[job.p as usize], lens[job.n as usize]);
        (d.total_p.max(d.total_n) - coupled, bad, (lp - ln).round() as i64, lp.round() as i64)
    }

    /// P2: the half-sum uncoupled length (lenP + lenN)/2 − coupled (in-window couplings, as `measure_inner`) and the
    /// track skew lenP − lenN of the escapes plus `em`. KiCad's uncoupled length is the first plus half the second's
    /// magnitude.
    fn unc_parts(&self, job: &PairJob, em: &Emitted, human: &Routes, esc_ids: &HashMap<usize, ItemId>) -> (f64, f64) {
        let mut r = Routes::new(self.chk.board.hash, "pair");
        let mut ids: Vec<ItemId> = Vec::new();
        for &ti in &job.esc_t {
            r.tracks.push(human.tracks[ti].clone());
            ids.push(esc_ids[&ti]);
        }
        for (t, &id) in em.tracks.iter().zip(&em.ids) {
            r.tracks.push(t.clone());
            ids.push(id);
        }
        for &vi in &job.esc_v {
            r.vias.push(human.vias[vi].clone());
        }
        r.vias.extend(em.vias.iter().cloned());
        let eps = self.chk.board.rules.kicad_eps;
        let d = length::diff_pair(&*self.chk, &r, &ids, job.p, job.n, None, eps);
        let coupled: i64 = d
            .coupled
            .iter()
            .filter(|c| {
                let (lo, _, hi) = job.rules.gap[c.layer as usize];
                !(lo.is_some_and(|m| c.gap < m - eps) || hi.is_some_and(|m| c.gap > m + eps))
            })
            .map(|c| c.len_n)
            .sum();
        ((d.total_p + d.total_n) as f64 / 2.0 - coupled as f64, (d.total_p - d.total_n) as f64)
    }

    /// P2: the pair's own tracks (not the kept escapes) in couplings outside the gap window, as `measure_inner`
    /// counts them: (layer, a, b) of both the P and the N track.
    fn gap_pieces(&self, job: &PairJob, em: &Emitted, human: &Routes, esc_ids: &HashMap<usize, ItemId>) -> Vec<(LayerId, Pt, Pt)> {
        let mut r = Routes::new(self.chk.board.hash, "pair");
        let mut ids: Vec<ItemId> = Vec::new();
        for &ti in &job.esc_t {
            r.tracks.push(human.tracks[ti].clone());
            ids.push(esc_ids[&ti]);
        }
        let ne = r.tracks.len();
        for (t, &id) in em.tracks.iter().zip(&em.ids) {
            r.tracks.push(t.clone());
            ids.push(id);
        }
        for &vi in &job.esc_v {
            r.vias.push(human.vias[vi].clone());
        }
        r.vias.extend(em.vias.iter().cloned());
        let eps = self.chk.board.rules.kicad_eps;
        let d = length::diff_pair(&*self.chk, &r, &ids, job.p, job.n, None, eps);
        let mut out = Vec::new();
        for c in &d.coupled {
            let (lo, _, hi) = job.rules.gap[c.layer as usize];
            if !(lo.is_some_and(|m| c.gap < m - eps) || hi.is_some_and(|m| c.gap > m + eps)) {
                continue;
            }
            for ti in [c.tp, c.tn] {
                if ti >= ne {
                    let t = &r.tracks[ti];
                    out.push((t.layer, t.a, t.b));
                }
            }
        }
        out
    }

    /// Triangular bumps (45° out, 90° apex, 45° back, away from the partner) on the shorter track's straight
    /// segments to add `need` nm of length. None when there was no room.
    fn bumps(&mut self, job: &PairJob, pieces: &Pieces, sides: &[i64], short_is_p: bool, need: f64, count: &mut usize) -> Option<Pieces> {
        let mut out = pieces.clone();
        let mut left = need;
        let net = if short_is_p { job.p } else { job.n };
        // pass 0: the coupled runs, away from the partner; pass 1 (still short): any segment, legs included, either
        // side for uncoupled pieces
        for pass in 0..2 {
            for pi in 0..out.len() {
                let side0 = sides[pi];
                if out[pi].0 != short_is_p || left <= 0.0 || (pass == 0 && side0 == 0) {
                    continue;
                }
                let try_sides: Vec<i64> = if side0 != 0 { vec![side0] } else { vec![1, -1] };
                let l = out[pi].1;
                let g = job.geo[l as usize]?;
                let pid = g.pid(short_is_p);
                // the partner's segments on this layer: a bump leg must not run parallel to one out of the gap window
                let partner: Vec<(Pt, Pt, Option<PadId>)> =
                    out.iter().filter(|x| x.0 != short_is_p && x.1 == l).flat_map(|x| x.2.windows(2).map(|w| (w[0], w[1], None)).collect::<Vec<_>>()).collect();
                let (mut i, tail) = if pass == 0 { (1, 2) } else { (0, 1) };
                while i + tail < out[pi].2.len() && left > 0.0 {
                    let (a, b) = (out[pi].2[i], out[pi].2[i + 1]);
                    let Some((k, len)) = dir_to(a, b) else {
                        i += 1;
                        continue;
                    };
                    // added length per unit t: axis 2√2 − 2 (base 2t), diagonal 2 − √2 (base t diagonal steps)
                    let coef = if k % 2 == 0 { 2.0 * SQRT2 - 2.0 } else { 2.0 - SQRT2 };
                    let margin = (g.s() / if k % 2 == 0 { 1 } else { 2 }).max(1);
                    let per = if k % 2 == 0 { 2 } else { 1 };
                    let tmax = (len - 2 * margin) / per;
                    if tmax < 1 {
                        i += 1;
                        continue;
                    }
                    let mut t = ((left / coef).ceil() as i64).clamp(1, tmax);
                    let mut placed = false;
                    // D0: a coupling test ran at this site / one passed coupling and failed legality
                    let (mut tried, mut leg_fail) = (false, false);
                    while t >= 1000 && !placed {
                        // from the segment start, so the rest of the segment can take more bumps
                        let x0 = add(a, mul(dv(k), margin));
                        for &side in &try_sides {
                            let apex = add(x0, mul(dv(rot(k, -side)), t));
                            let x1 = add(apex, mul(dv(rot(k, side)), t));
                            if dir_to(x0, x1).map(|x| x.0) != Some(k) {
                                continue;
                            }
                            let legs = [(x0, apex, None), (apex, x1, None)];
                            let free = if short_is_p { coupling_ok(&self.chk.board, &g, l, &legs, &partner) } else { coupling_ok(&self.chk.board, &g, l, &partner, &legs) };
                            tried = true;
                            if free && self.chk.legal_segment(pid, l, x0, apex, net).is_empty() && self.chk.legal_segment(pid, l, apex, x1, net).is_empty() {
                                out[pi].2.splice(i + 1..i + 1, [x0, apex, x1]);
                                left -= coef * t as f64;
                                *count += 1;
                                placed = true;
                                // on to the rest of the segment (x1 → b)
                                i += 3;
                                break;
                            }
                            leg_fail |= free;
                        }
                        if !placed {
                            t = t * 2 / 3;
                        }
                    }
                    if !placed {
                        if tried {
                            self.tunerej[if leg_fail { 2 } else { 1 }] += 1;
                        }
                        i += 1;
                    }
                }
            }
            if left <= 0.0 {
                break;
            }
        }
        if left > 0.0 {
            return None;
        }
        Some(out)
    }

    /// Accordion periods on the shorter track to add `need` nm of length (skew). One period is a gable: out
    /// perpendicular by t, a 45° roof (two diagonal legs of d steps), back perpendicular to the base. No leg runs
    /// parallel to the base, so none couples with the partner's run beside it, and every corner is 45° or 90°.
    /// Pass 0: the short track's uncoupled straight segments. These are free: its uncoupled length can grow up to
    /// the long net's without raising the pair's uncoupled length (max(total P, total N) − coupled).
    /// Pass 1: its coupled runs, away from the partner. Each gable's base is counted against `u_room`, because the
    /// partner's run there becomes uncoupled. Amplitude per period comes from legality queries (at most 2.5 mm, cut
    /// by thirds down to two track widths). None when there was no room.
    #[allow(clippy::too_many_arguments)]
    fn accordion(&mut self, job: &PairJob, pieces: &Pieces, short_is_p: bool, need: f64, u_room: f64, count: &mut usize) -> Option<Pieces> {
        let mut out = pieces.clone();
        let mut left = need;
        let mut room = u_room;
        let net = if short_is_p { job.p } else { job.n };
        for pass in 0..2 {
            for pi in 0..out.len() {
                if out[pi].0 != short_is_p || left <= 0.0 {
                    continue;
                }
                let l = out[pi].1;
                let Some(g) = job.geo[l as usize] else { continue };
                let pid = g.pid(short_is_p);
                let w = if short_is_p { g.wp } else { g.wn };
                let clr = self.chk.board.profiles[pid as usize].clr;
                let partner: Vec<(Pt, Pt, Option<PadId>)> =
                    out.iter().filter(|x| x.0 != short_is_p && x.1 == l).flat_map(|x| x.2.windows(2).map(|w| (w[0], w[1], None)).collect::<Vec<_>>()).collect();
                let mut i = 0;
                while i + 1 < out[pi].2.len() && left > 0.0 {
                    let (a, b) = (out[pi].2[i], out[pi].2[i + 1]);
                    let Some((k, n)) = dir_to(a, b) else {
                        i += 1;
                        continue;
                    };
                    // u: length of one step of heading k (and of its perpendicular); ud: of a 45° neighbour; fpd:
                    // steps of k one roof step pair advances
                    let (u, ud, fpd) = if k % 2 == 0 { (1.0, SQRT2, 2) } else { (SQRT2, 1.0, 1) };
                    let coupled = coupled_seg(&g, a, b, &partner);
                    if coupled != (pass == 1) {
                        i += 1;
                        continue;
                    }
                    // leg pitch: track width + max(clearance, width); roof d steps each way, f steps of k under it
                    let pitch = (w + clr.max(w)) as f64;
                    let d = ((pitch / (fpd as f64 * u)).ceil() as i64).max(1);
                    let f = fpd * d;
                    let hs = (pitch / u).ceil() as i64;
                    let ms = hs;
                    let roof_add = 2.0 * d as f64 * ud - f as f64 * u;
                    let base_cost = if pass == 1 { f as f64 * u + 2_000.0 } else { 0.0 };
                    let mut x = add(a, mul(dv(k), ms));
                    let mut rest = n - ms;
                    let mut new_pts: Vec<Pt> = Vec::new();
                    while rest >= f + hs + ms && left > 0.0 && room >= base_cost {
                        let mut t = (((left - roof_add).max(0.0) / (2.0 * u)).ceil() as i64).max(1).min((2_500_000.0 / u) as i64);
                        let mut ok: Option<[Pt; 4]> = None;
                        // D0: the site is under the amplitude floor / one test passed coupling and failed legality
                        let (below, mut leg_fail) = (t as f64 * u < (2 * w) as f64, false);
                        while ok.is_none() && t as f64 * u >= (2 * w) as f64 {
                            for side in [1i64, -1] {
                                let kp = rot(k, 2 * side);
                                let p1 = add(x, mul(dv(kp), t));
                                let p2 = add(p1, mul(dv(rot(k, side)), d));
                                let p3 = add(p2, mul(dv(rot(k, -side)), d));
                                let p4 = add(x, mul(dv(k), f));
                                let legs = [(x, p1, None), (p1, p2, None), (p2, p3, None), (p3, p4, None)];
                                // nearby parallel partner pieces only; the exact measure decides the rest
                                let near = self.acc_near * g.s() as f64;
                                let free = if short_is_p {
                                    coupling_ok_within(&self.chk.board, &g, l, &legs, &partner, near)
                                } else {
                                    coupling_ok_within(&self.chk.board, &g, l, &partner, &legs, near)
                                };
                                if free && legs.iter().all(|s| self.chk.legal_segment(pid, l, s.0, s.1, net).is_empty()) {
                                    ok = Some([p1, p2, p3, p4]);
                                    break;
                                }
                                leg_fail |= free;
                                if self.dbg && t as f64 * u < (3 * w) as f64 {
                                    let c: Vec<_> = legs.iter().map(|s| self.chk.legal_segment(pid, l, s.0, s.1, net).first().map(|c| (format!("{:?}", c), self.conflict_net(c)))).collect();
                                    eprintln!("    gable x {:?} side {} t {:.3} mm: coupling ok {} legs {:?}", (x.x, x.y), side, t as f64 * u * 1e-6, free, c);
                                }
                            }
                            if ok.is_none() {
                                t = t * 2 / 3;
                            }
                        }
                        if ok.is_none() {
                            self.tunerej[if below { 0 } else if leg_fail { 2 } else { 1 }] += 1;
                        }
                        match ok {
                            Some([p1, p2, p3, p4]) => {
                                new_pts.extend([x, p1, p2, p3, p4]);
                                left -= 2.0 * t as f64 * u + roof_add;
                                room -= base_cost;
                                *count += 1;
                                x = add(p4, mul(dv(k), hs));
                                rest -= f + hs;
                            }
                            None => {
                                x = add(x, mul(dv(k), hs));
                                rest -= hs;
                            }
                        }
                    }
                    if self.dbg {
                        eprintln!(
                            "  accordion pass {}: piece {} L{} seg {} d{} {:.3} mm{} (gable f {} hs {} steps, room {:.3} mm): periods {} left {:.3} mm",
                            pass,
                            pi,
                            l,
                            i,
                            k,
                            n as f64 * u * 1e-6,
                            if coupled { " coupled" } else { "" },
                            f,
                            hs,
                            room * 1e-6,
                            new_pts.len() / 5,
                            left * 1e-6
                        );
                    }
                    if new_pts.is_empty() {
                        i += 1;
                    } else {
                        let m = new_pts.len();
                        out[pi].2.splice(i + 1..i + 1, new_pts);
                        i += m + 1;
                    }
                }
            }
        }
        if left > 0.0 {
            return None;
        }
        Some(out)
    }

    /// One connection of the pair, routed (not committed): pieces, vias, the outward side of each piece, cost.
    #[allow(clippy::type_complexity)]
    /// A15 test: the job's geometry gives at least one port at every end of every connection (flow-through
    /// connections, made as two straight tracks, need none).
    fn ports_everywhere(&mut self, job: &PairJob) -> bool {
        let same_fp = |b: &Board, x: &Term, y: &Term| match (x.pad, y.pad) {
            (Some(p), Some(q)) => b.pads[p as usize].fp == b.pads[q as usize].fp,
            _ => false,
        };
        for seg in &job.segs {
            let (a, b) = (&seg[0], &seg[1]);
            if same_fp(&self.chk.board, &a.0, &b.0) && same_fp(&self.chk.board, &a.1, &b.1) {
                continue;
            }
            if self.ports(job, &a.0, &a.1, 1).is_empty() || self.ports(job, &b.0, &b.1, 1).is_empty() {
                return false;
            }
        }
        true
    }

    fn route_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2], pops_out: &mut usize) -> Result<(Pieces, PVias, Vec<i64>), String> {
        let keep = self.keep_ports;
        let (a, b) = (&seg[0], &seg[1]);
        // flow-through (both ends on one part): the two straight tracks, as the footprint dictates
        let same_fp = |x: &Term, y: &Term| match (x.pad, y.pad) {
            (Some(p), Some(q)) => self.chk.board.pads[p as usize].fp == self.chk.board.pads[q as usize].fp,
            _ => false,
        };
        if same_fp(&a.0, &b.0) && same_fp(&a.1, &b.1) {
            if let Some(r) = self.direct_seg(job, seg) {
                return Ok(r);
            }
        }
        self.pdbg = [0; 3];
        let tp = Instant::now();
        let src = self.ports(job, &a.0, &a.1, keep);
        let pd0 = self.pdbg;
        let tgt = self.ports(job, &b.0, &b.1, keep);
        self.prof.ports_s += tp.elapsed().as_secs_f64();
        if self.dbg {
            eprintln!("  port rejects (run, P legs, N legs): src {:?} tgt {:?}", pd0, [self.pdbg[0] - pd0[0], self.pdbg[1] - pd0[1], self.pdbg[2] - pd0[2]]);
            for (nm, t) in [("P0", &a.0), ("N0", &a.1), ("P1", &b.0), ("N1", &b.1)] {
                eprintln!("  {} {:?} layers {:x} pad {:?}", nm, (t.pt.x, t.pt.y), t.layers, t.pad);
            }
            for (nm, v) in [("src", &src), ("tgt", &tgt)] {
                for x in v {
                    let q = self.lat.node_pos(x.node);
                    eprintln!("  {} L{} {:?} d{} s{} u {:.0} skew {:.0} legs {}/{}", nm, self.lat.layer_of(x.node), (q.x, q.y), x.d, x.sigma, x.u, x.skew, x.leg_p.len(), x.leg_n.len());
                }
            }
        }
        let (p, v, s, _, _) = self.search_ports(job, seg, &src, &tgt, pops_out)?;
        Ok((p, v, s))
    }

    /// The coupled search of one connection from the given ports, on both sides of P: the cheaper realised result,
    /// with the via-terminal indices (`Port::vt`) of its two ports (0 for pad ports and for the direct tracks).
    /// With no port at an end, or no result, the direct tracks, else the reasons.
    #[allow(clippy::type_complexity)]
    fn search_ports(&mut self, job: &PairJob, seg: &[(Term, Term); 2], src: &[Port], tgt: &[Port], pops_out: &mut usize) -> Result<(Pieces, PVias, Vec<i64>, u8, u8), String> {
        let direct = |me: &mut Self| me.direct_seg(job, seg).map(|(p, v, s)| (p, v, s, 0u8, 0u8));
        if src.is_empty() || tgt.is_empty() {
            return direct(self).ok_or(format!("no-port:{}:{}", src.len(), tgt.len()));
        }
        let mut best: Option<(f64, Pieces, PVias, Vec<i64>, u8, u8)> = None;
        let mut fails: Vec<String> = Vec::new();
        // diagnostics: the ports of the two ends share no layer, so any path needs a via pair ("-xl")
        let lm = |v: &[Port], lat: &Lattice| v.iter().fold(0 as LayerSet, |m, x| m | layer_bit(lat.layer_of(x.node)));
        let xl = if lm(src, &self.lat) & lm(tgt, &self.lat) == 0 { "-xl" } else { "" };
        for sigma in [1i64, -1] {
            let sps: Vec<&Port> = src.iter().filter(|p| p.sigma == sigma).collect();
            // at the far end the run arrives heading d + 4, where P's side flips
            let tps: Vec<&Port> = tgt.iter().filter(|p| p.sigma == -sigma).collect();
            if sps.is_empty() || tps.is_empty() {
                continue;
            }
            let ts = Instant::now();
            let (res, pops) = self.search(job, &sps, &tps, sigma);
            self.prof.search_s += ts.elapsed().as_secs_f64();
            self.prof.searches += 1;
            self.prof.pops += pops as u64;
            *pops_out += pops;
            if self.dbg {
                eprintln!("  search sigma {} ports {}/{}: pops {} found {}", sigma, sps.len(), tps.len(), pops, res.as_ref().map_or("no".to_string(), |r| format!("cost {:.0} len {}", r.3, r.0.len())));
            }
            let Some((chain, si, ti, cost, ai, aj)) = res else {
                fails.push(format!("no-path{}{}", if pops > self.max_pops { "-pops" } else { "" }, xl));
                continue;
            };
            if best.as_ref().is_some_and(|x| x.0 <= cost) {
                continue;
            }
            let (mut sp, mut tp) = (sps[si].clone(), tps[ti].clone());
            // P2: the leg alternatives the goal chose
            for (port, k) in [(&mut sp, ai), (&mut tp, aj)] {
                if k > 0 {
                    let (lp, ln, u, skew) = port.alts[k].clone();
                    (port.leg_p, port.leg_n, port.u, port.skew) = (lp, ln, u, skew);
                    self.p2_diag[2] += 1;
                }
            }
            if self.dbg && std::env::var("PCBR_PAIR_DEBUG_PIECES").is_ok() {
                // the centreline: layer, position and heading where each heading starts
                let mut s = String::new();
                let mut last = usize::MAX;
                for &(nd, d) in &chain {
                    if d != last {
                        let q = self.lat.node_pos(nd);
                        s.push_str(&format!(" L{}({},{})d{}", self.lat.layer_of(nd), q.x, q.y, d));
                        last = d;
                    }
                }
                eprintln!("  chain sigma {} src d{} tgt d{}:{}", sigma, sp.d, tp.d, s);
            }
            let tr = Instant::now();
            let rz = self.realise(job, &chain, &sp, &tp, sigma);
            self.prof.realise_s += tr.elapsed().as_secs_f64();
            let Some((pieces, vias)) = rz else {
                fails.push("realise".into());
                continue;
            };
            let sides = pieces.iter().map(|x| if x.0 { sigma } else { -sigma }).collect();
            best = Some((cost, pieces, vias, sides, sp.vt, tp.vt));
        }
        match best {
            Some((_, p, v, s, a, b)) => Ok((p, v, s, a, b)),
            None => direct(self).ok_or(if fails.is_empty() { "no-side".into() } else { fails.join("+") }),
        }
    }

    /// Straight P and N tracks terminal to terminal (any angle) on a common layer, when legal and clear of each
    /// other.
    fn direct_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2]) -> Option<(Pieces, PVias, Vec<i64>)> {
        let ((p0, n0), (p1, n1)) = (&seg[0], &seg[1]);
        let common = p0.layers & n0.layers & p1.layers & n1.layers;
        for &l in &self.sig {
            if common & layer_bit(l) == 0 {
                continue;
            }
            let Some(g) = job.geo[l as usize] else { continue };
            if !self.chk.legal_segment(g.pid_p, l, p0.pt, p1.pt, job.p).is_empty() || !self.chk.legal_segment(g.pid_n, l, n0.pt, n1.pt, job.n).is_empty() {
                continue;
            }
            let clr = self.chk.board.profiles[g.pid_p as usize].clr.max(self.chk.board.profiles[g.pid_n as usize].clr);
            let a = Shape::Capsule { a: p0.pt, b: p1.pt, r: (g.wp + 1) / 2 };
            let c = Shape::Capsule { a: n0.pt, b: n1.pt, r: (g.wn + 1) / 2 };
            if !shape_ge(&a, &c, clr) {
                continue;
            }
            return Some((vec![(true, l, vec![p0.pt, p1.pt]), (false, l, vec![n0.pt, n1.pt])], Vec::new(), vec![0, 0]));
        }
        None
    }

    /// M1 (review B §3 and "Final"): a dogbone at a single-layer pad end. A via pair sits next to the two pads,
    /// each via reached from its own pad by a stub on the pad layer. The via pitch is max(via rule pitch, track
    /// centre distance) (P0); the centre is a lattice node within 1.5 mm of the pads' midpoint; the via pair lies
    /// across one of four axes. Stubs have one or two segments and are at most 1.5 mm. They are legal against
    /// everything, including the partner's via and stub, and never parallel outside their pads out of the gap
    /// window (A12 (a)). Ranked by max stub + 0.5 × |stub difference|. Returns the two via terminals, the stubs
    /// and the vias.
    fn dogbone_end(&mut self, job: &PairJob, tp: &Term, tn: &Term) -> Option<(Term, Term, Pieces, PVias)> {
        self.vterm_cands(job, tp, tn, 1, usize::MAX).into_iter().next()
    }

    /// M1 and P1: up to `k` dogbones at a single-layer pad end, in M1's order (spans with the fewest layers first,
    /// then by the rank of `dogbone_end`), at most `per_oct` of them with their via pair's centre in one octant
    /// around the pads' midpoint. M1 takes the first (k = 1).
    fn vterm_cands(&mut self, job: &PairJob, tp: &Term, tn: &Term, k: usize, per_oct: usize) -> Vec<(Term, Term, Pieces, PVias)> {
        const R: f64 = 1_500_000.0;
        let mut out: Vec<(Term, Term, Pieces, PVias)> = Vec::new();
        if tp.pad.is_none() || tn.pad.is_none() || tp.layers.count_ones() != 1 || tp.layers != tn.layers {
            return out;
        }
        let l = tp.layers.trailing_zeros() as LayerId;
        let Some(g) = job.geo[l as usize] else { return out };
        let mut noct = [0usize; 8];
        let sigl: LayerSet = self.sig.iter().fold(0, |m, &x| m | layer_bit(x));
        let mid = Pt::new((tp.pt.x + tn.pt.x) / 2, (tp.pt.y + tn.pt.y) / 2);
        let p = self.lat.pitch;
        let ri = (R as i64) / p + 1;
        let (cx, cy) = (self.lat.floor_ix(mid.x), self.lat.floor_iy(mid.y));
        // spans through the pad layer and at least one other signal layer, fewest layers first
        let bd = &self.chk.board;
        let mut spans: Vec<SpanId> = (0..bd.spans.len() as SpanId)
            .filter(|&s| {
                let lm = bd.spans[s as usize].layers() & sigl;
                lm & layer_bit(l) != 0 && lm & !layer_bit(l) != 0
            })
            .collect();
        spans.sort_by_key(|&s| (bd.spans[s as usize].bot - bd.spans[s as usize].top, s));
        for span in spans {
            let rr = (self.chk.via_rule(job.p, span, mid).cloned(), self.chk.via_rule(job.n, span, mid).cloned());
            let (Some(rp), Some(rn)) = rr else { continue };
            let (dia, drill) = (rp.dia.max(rn.dia), rp.drill.max(rn.drill));
            let pv = (dia + rp.clr.max(rn.clr)).max(drill + rp.h2h.max(rn.h2h)).max((dia + drill + 1) / 2 + rp.hclr.max(rn.hclr)) + 4;
            let half = (pv.max(g.s()) + 1) / 2;
            let hd = (half as f64 / SQRT2).ceil() as i64;
            let offs = [Pt::new(half, 0), Pt::new(hd, hd), Pt::new(0, half), Pt::new(-hd, hd)];
            let mut cand: Vec<(f64, Pt, Pt)> = Vec::new();
            for iy in cy - ri..=cy + ri + 1 {
                for ix in cx - ri..=cx + ri + 1 {
                    if !self.lat.valid(ix, iy) {
                        continue;
                    }
                    let c = self.lat.pos(ix as u32, iy as u32);
                    if dlen(c, mid) > R {
                        continue;
                    }
                    for o in offs {
                        for (vp, vn) in [(add(c, o), sub(c, o)), (sub(c, o), add(c, o))] {
                            let (dp, dn) = (dlen(tp.pt, vp), dlen(tn.pt, vn));
                            if dp <= R && dn <= R {
                                cand.push((dp.max(dn) + 0.5 * (dp - dn).abs(), vp, vn));
                            }
                        }
                    }
                }
            }
            cand.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
            let sl = self.chk.board.spans[span as usize].layers() & sigl;
            for &(_, vp, vn) in cand.iter().take(3000) {
                if out.len() >= k {
                    return out;
                }
                let c = Pt::new((vp.x + vn.x) / 2 - mid.x, (vp.y + vn.y) / 2 - mid.y);
                let oct = if c.x == 0 && c.y == 0 { 0 } else { (((c.y as f64).atan2(c.x as f64) + std::f64::consts::PI) / std::f64::consts::FRAC_PI_4) as usize % 8 };
                if noct[oct] >= per_oct {
                    continue;
                }
                if let Some((sp, sn)) = self.dogbone_try(job, &g, l, span, tp, tn, vp, vn, R) {
                    noct[oct] += 1;
                    let tp2 = Term { pt: vp, layers: sl, pad: None, arr: None, dir: None };
                    let tn2 = Term { pt: vn, layers: sl, pad: None, arr: None, dir: None };
                    out.push((tp2, tn2, vec![(true, l, sp), (false, l, sn)], vec![(true, span, vp), (false, span, vn)]));
                }
            }
        }
        out
    }

    /// One dogbone candidate: both vias legal, both stubs legal (N's against P's via and stub), stubs not coupled
    /// outside their pads out of the gap window. The stubs, P's then N's.
    #[allow(clippy::too_many_arguments)]
    fn dogbone_try(&mut self, job: &PairJob, g: &Geo, l: LayerId, span: SpanId, tp: &Term, tn: &Term, vp: Pt, vn: Pt, rmax: f64) -> Option<(Vec<Pt>, Vec<Pt>)> {
        if self.chk.via_rule(job.p, span, vp).is_none() || self.chk.via_rule(job.n, span, vn).is_none() {
            return None;
        }
        if !self.via_legal(span, vp, job.p).is_empty() {
            return None;
        }
        let stub = |me: &Self, is_p: bool, a: Pt, b: Pt, net: NetId| -> Option<Vec<Pt>> {
            oct_paths(a, b).into_iter().take(6).find(|path| {
                plen(path) <= rmax && path.windows(2).all(|w| w[0] == w[1] || me.chk.legal_segment(g.pid(is_p), l, w[0], w[1], net).is_empty())
            })
        };
        let sp = stub(self, true, tp.pt, vp, job.p)?;
        // P's stub and via in the checker while N's are tested
        let mut tmp: Vec<ItemId> = Vec::new();
        for w in sp.windows(2) {
            if w[0] != w[1] {
                tmp.push(self.chk.add_segment(g.pid_p, l, w[0], w[1], job.p, "-"));
            }
        }
        tmp.extend(self.via_add(span, vp, job.p));
        let sn = if self.via_legal(span, vn, job.n).is_empty() { stub(self, false, tn.pt, vn, job.n) } else { None };
        for id in tmp {
            self.chk.remove(id);
        }
        let sn = sn?;
        let segs = |pts: &[Pt], pad: Option<PadId>| pts.windows(2).filter(|w| w[0] != w[1]).map(|w| (w[0], w[1], pad)).collect::<Vec<_>>();
        if !coupling_ok(&self.chk.board, g, l, &segs(&sp, tp.pad), &segs(&sn, tn.pad)) {
            return None;
        }
        Some((sp, sn))
    }

    /// M1: the connection's coupled search again, from a dogbone at each single-layer pad end (`dogbone_end`).
    /// The stubs and vias stay in the checker while the trunk is searched and are emitted with it.
    fn dogbone_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2], pops: &mut usize, st: &mut PairStat) -> Option<(Pieces, PVias, Vec<i64>)> {
        let mut s2 = seg.clone();
        let (mut pre_p, mut pre_v): (Pieces, PVias) = (Vec::new(), Vec::new());
        for e in 0..2 {
            let (a, b) = (&seg[e].0, &seg[e].1);
            if a.pad.is_none() || b.pad.is_none() || a.layers.count_ones() != 1 || a.layers != b.layers {
                continue;
            }
            st.dgb_tried += 1;
            if let Some((ta, tb, pc, vs)) = self.dogbone_end(job, a, b) {
                st.dgb_found += 1;
                s2[e] = (ta, tb);
                pre_p.extend(pc);
                pre_v.extend(vs);
            }
        }
        if pre_v.is_empty() {
            return None;
        }
        let mut tmp: Vec<ItemId> = Vec::new();
        for (is_p, l, pts) in &pre_p {
            let g = job.geo[*l as usize]?;
            let net = if *is_p { job.p } else { job.n };
            for w in pts.windows(2) {
                if w[0] != w[1] {
                    tmp.push(self.chk.add_segment(g.pid(*is_p), *l, w[0], w[1], net, "-"));
                }
            }
        }
        for &(is_p, span, p) in &pre_v {
            tmp.extend(self.chk.add_via(span, p, if is_p { job.p } else { job.n }, "-"));
        }
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        let r = self.route_seg(job, &s2, pops);
        for id in tmp {
            self.chk.remove(id);
        }
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        let (p, v, s) = r.ok()?;
        let side_p = p.iter().zip(s.iter()).find(|(x, _)| x.0).map_or(1, |(_, &sd)| sd);
        let mut sides: Vec<i64> = pre_p.iter().map(|x| if x.0 { side_p } else { -side_p }).collect();
        let mut pieces = pre_p;
        pieces.extend(p);
        sides.extend(s);
        let mut vias = pre_v;
        vias.extend(v);
        Some((pieces, vias, sides))
    }

    /// P1: the connection's coupled search from the pad ports and, at each single-layer pad end, the ports of up to
    /// `P1_SITES` via terminals (`vterm_cands`, at most 2 per octant), all at once, with the trunk on one layer. A
    /// via terminal's ports are on the span's signal layers without the pad layer and carry its stubs in `u` and
    /// `skew` and the via cost in `g0`. With the trunk on one layer, a port whose layer has no port at the other end
    /// cannot be used and is dropped; without a via port left the search is not run (it would be a part of the
    /// failed pad-port search). The same attempt loop as the pad-port search: an emit failure blocks the centreline
    /// near the failing item and searches again, at most `retries` times. The chosen terminal's stubs and vias are
    /// emitted with the trunk; they are not in the checker during the search, so `emit` tests them.
    fn vterm_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2], retries: usize, pops: &mut usize, st: &mut PairStat) -> Option<(Emitted, Pieces, PVias, Vec<i64>)> {
        let keep = self.keep_ports;
        let mut ends: Vec<Vec<Port>> = Vec::new();
        let mut pres: Vec<Vec<(Pieces, PVias)>> = vec![Vec::new(), Vec::new()];
        for e in 0..2 {
            let (a, b) = (&seg[e].0, &seg[e].1);
            let mut v = self.ports(job, a, b, keep);
            for (mut ta, mut tb, pc, vs) in self.vterm_cands(job, a, b, P1_SITES, 2) {
                let (lsp, lsn) = (plen(&pc[0].2), plen(&pc[1].2));
                let k = pres[e].len() as u8 + 1;
                ta.layers &= !layer_bit(pc[0].1);
                tb.layers &= !layer_bit(pc[0].1);
                for mut port in self.ports(job, &ta, &tb, keep) {
                    // legs P a0, N b0 (port_at: u = max, skew = a0 - b0), each lengthened by its stub
                    let (a0, b0) = if port.skew >= 0.0 { (port.u, port.u - port.skew) } else { (port.u + port.skew, port.u) };
                    let (a1, b1) = (a0 + lsp, b0 + lsn);
                    port.u = a1.max(b1);
                    port.skew = a1 - b1;
                    port.score = port.u + 0.5 * port.skew.abs();
                    port.vt = k;
                    port.g0 = self.via_cost;
                    if self.p2 {
                        port.alts = vec![(port.leg_p.clone(), port.leg_n.clone(), port.u, port.skew)];
                    }
                    v.push(port);
                }
                pres[e].push((pc, vs));
            }
            ends.push(v);
        }
        let nsites = pres[0].len() + pres[1].len();
        if nsites == 0 {
            return None;
        }
        st.vt_sites += nsites;
        // one-layer trunk: keep the ports on layers the other end has ports on
        let lm = |me: &Self, v: &[Port]| v.iter().fold(0 as LayerSet, |m, p| m | layer_bit(me.lat.layer_of(p.node)));
        let (m0, m1) = (lm(self, &ends[0]), lm(self, &ends[1]));
        ends[0].retain(|p| m1 & layer_bit(self.lat.layer_of(p.node)) != 0);
        ends[1].retain(|p| m0 & layer_bit(self.lat.layer_of(p.node)) != 0);
        let cnt = |v: &[Port]| (v.iter().filter(|p| p.vt == 0).count(), v.iter().filter(|p| p.vt > 0).count());
        let (c0, c1) = (cnt(&ends[0]), cnt(&ends[1]));
        if c0.1 + c1.1 == 0 {
            if self.dbg {
                eprintln!("  vterm: sites {}/{}, no via port on a layer the other end reaches", pres[0].len(), pres[1].len());
            }
            return None;
        }
        st.vt_tried += 1;
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        self.blocked.clear();
        self.blocked_vias.clear();
        let mut out = None;
        for attempt in 0..=retries {
            self.no_midvia = true;
            let r = self.search_ports(job, seg, &ends[0], &ends[1], pops);
            self.no_midvia = false;
            if self.dbg {
                eprintln!(
                    "  vterm: sites {}/{}, ports (pad, via) {:?} / {:?}, attempt {}: {}",
                    pres[0].len(),
                    pres[1].len(),
                    c0,
                    c1,
                    attempt,
                    match &r {
                        Ok((.., a, b)) => format!("ok, terminals {} / {}", a, b),
                        Err(e) => e.clone(),
                    }
                );
            }
            let Ok((p, v, s, ka, kb)) = r else { break };
            let side_p = p.iter().zip(s.iter()).find(|(x, _)| x.0).map_or(1, |(_, &sd)| sd);
            let (mut pieces, mut vias, mut sides): (Pieces, PVias, Vec<i64>) = (Vec::new(), Vec::new(), Vec::new());
            for (e, k) in [(0usize, ka), (1usize, kb)] {
                if k > 0 {
                    let (pc, vs) = &pres[e][k as usize - 1];
                    sides.extend(pc.iter().map(|x| if x.0 { side_p } else { -side_p }));
                    pieces.extend(pc.iter().cloned());
                    vias.extend(vs.iter().copied());
                }
            }
            pieces.extend(p);
            sides.extend(s);
            vias.extend(v);
            if let Some(em) = self.emit(job, &pieces, &vias) {
                out = Some((em, pieces, vias, sides));
                break;
            }
            if self.dbg {
                eprintln!("  vterm: emit failed at {:?}", self.last_bad);
            }
            let Some((l, a, b)) = self.last_bad.take() else { break };
            if attempt == retries {
                break;
            }
            if l == 255 {
                self.blocked_vias.push(a);
            }
            self.block_near(job, l, a, b);
        }
        self.blocked.clear();
        self.blocked_vias.clear();
        out
    }

    /// Uncoupled fallback for a connection the coupled search could not make (short layer changes next to pads,
    /// cramped ends): each net alone, terminal to terminal in one or two octilinear segments on a common layer, or
    /// with one via and such legs on each side; P first, then N clear of it. The pair's uncoupled budget is checked
    /// afterwards like any other route.
    fn uncoupled_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2]) -> Option<(Pieces, PVias, Vec<i64>)> {
        let mut pieces: Pieces = Vec::new();
        let mut vias: PVias = Vec::new();
        let mut tmp: Vec<ItemId> = Vec::new();
        let p = self.lat.pitch;
        let mut ok = true;
        for (is_p, net, t0, t1) in [(true, job.p, &seg[0].0, &seg[1].0), (false, job.n, &seg[0].1, &seg[1].1)] {
            let mut best: Option<(f64, Vec<(LayerId, Vec<Pt>)>, Option<(SpanId, Pt)>)> = None;
            // one layer
            for &l in &self.sig {
                if t0.layers & t1.layers & layer_bit(l) == 0 {
                    continue;
                }
                let Some(g) = job.geo[l as usize] else { continue };
                for path in oct_paths(t0.pt, t1.pt).into_iter().take(8) {
                    let len = plen(&path);
                    if best.as_ref().is_some_and(|b| b.0 <= len) {
                        break;
                    }
                    if path.windows(2).all(|w| self.chk.legal_segment(g.pid(is_p), l, w[0], w[1], net).is_empty()) {
                        best = Some((len, vec![(l, path)], None));
                        break;
                    }
                }
            }
            // one via
            if best.is_none() {
                let mid = Pt::new((t0.pt.x + t1.pt.x) / 2, (t0.pt.y + t1.pt.y) / 2);
                let rr = (dlen(t0.pt, t1.pt) / 2.0 + 1_000_000.0).min(3_000_000.0);
                let ri = (rr / p as f64).ceil() as i64;
                let (cx, cy) = (self.lat.floor_ix(mid.x), self.lat.floor_iy(mid.y));
                let mut cand: Vec<(f64, Pt)> = Vec::new();
                for iy in cy - ri..=cy + ri + 1 {
                    for ix in cx - ri..=cx + ri + 1 {
                        if self.lat.valid(ix, iy) {
                            let q = self.lat.pos(ix as u32, iy as u32);
                            cand.push((dlen(t0.pt, q) + dlen(q, t1.pt), q));
                        }
                    }
                }
                cand.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
                let bd_spans = self.chk.board.spans.len() as SpanId;
                'cand: for &(lb, v) in cand.iter().take(4000) {
                    if best.as_ref().is_some_and(|b| b.0 <= lb) {
                        break;
                    }
                    for span in 0..bd_spans {
                        let lm = self.chk.board.spans[span as usize].layers();
                        if self.chk.via_rule(net, span, v).is_none() || !self.chk.legal_via(0, span, v, net).is_empty() {
                            continue;
                        }
                        let mut legs: Vec<(LayerId, Vec<Pt>)> = Vec::new();
                        for t in [t0, t1] {
                            let mut found: Option<(f64, LayerId, Vec<Pt>)> = None;
                            for &l in &self.sig {
                                if lm & t.layers & layer_bit(l) == 0 {
                                    continue;
                                }
                                let Some(g) = job.geo[l as usize] else { continue };
                                for path in oct_paths(t.pt, v).into_iter().take(6) {
                                    let len = plen(&path);
                                    if found.as_ref().is_some_and(|f| f.0 <= len) {
                                        break;
                                    }
                                    if path.windows(2).all(|w| self.chk.legal_segment(g.pid(is_p), l, w[0], w[1], net).is_empty()) {
                                        found = Some((len, l, path));
                                        break;
                                    }
                                }
                            }
                            match found {
                                Some((_, l, path)) => legs.push((l, path)),
                                None => continue 'cand,
                            }
                        }
                        let len = plen(&legs[0].1) + plen(&legs[1].1);
                        let mut l1 = legs.pop().unwrap();
                        l1.1.reverse();
                        legs.push(l1);
                        if best.as_ref().map_or(true, |b| len < b.0) {
                            best = Some((len, legs, Some((span, v))));
                        }
                        continue 'cand;
                    }
                }
            }
            let Some((_, legs, via)) = best else {
                ok = false;
                break;
            };
            for (l, path) in legs {
                let g = job.geo[l as usize].unwrap();
                for w in path.windows(2) {
                    if w[0] != w[1] {
                        tmp.push(self.chk.add_segment(g.pid(is_p), l, w[0], w[1], net, "-"));
                    }
                }
                pieces.push((is_p, l, path));
            }
            if let Some((span, v)) = via {
                if let Some(id) = self.chk.add_via(span, v, net, "-") {
                    tmp.push(id);
                }
                vias.push((is_p, span, v));
            }
        }
        for id in tmp {
            self.chk.remove(id);
        }
        if !ok {
            return None;
        }
        let sides = vec![0; pieces.len()];
        Some((pieces, vias, sides))
    }

    /// Window lattice nodes a terminal joins by a legal stub of one or two octilinear segments, on every layer of the
    /// terminal the net has a profile on: (node, stub cost in pitches, stub from the terminal to the node).
    fn sn_access(&self, loc: &Lattice, pid: &[Option<ProfId>], net: NetId, t: &Term) -> Vec<(u32, f32, Vec<Pt>)> {
        let mut out = Vec::new();
        let (fx, fy) = (loc.floor_ix(t.pt.x), loc.floor_iy(t.pt.y));
        for &l in &self.sig {
            let Some(p) = pid[l as usize] else { continue };
            if t.layers & layer_bit(l) == 0 {
                continue;
            }
            if loc.on_lattice(t.pt) {
                if loc.valid(fx, fy) {
                    out.push((loc.node(l, fx as u32, fy as u32), 0.0, vec![t.pt]));
                }
                continue;
            }
            for dy in -1..=2i64 {
                for dx in -1..=2i64 {
                    let (ix, iy) = (fx + dx, fy + dy);
                    if !loc.valid(ix, iy) {
                        continue;
                    }
                    let q = loc.pos(ix as u32, iy as u32);
                    for path in oct_paths(t.pt, q).into_iter().take(4) {
                        if path.windows(2).all(|w| w[0] == w[1] || (self.chk.segment_static_ok(p, l, w[0], w[1], net) && self.chk.legal_segment(p, l, w[0], w[1], net).is_empty())) {
                            out.push((loc.node(l, ix as u32, iy as u32), (plen(&path) / loc.pitch as f64) as f32, path));
                            break;
                        }
                        if self.dbg && dx == 0 && dy == 0 {
                            let c = path.windows(2).filter(|w| w[0] != w[1]).flat_map(|w| self.chk.legal_segment(p, l, w[0], w[1], net)).next();
                            eprintln!("  access L{} {:?} -> {:?}: static_ok {} conflict {:?} {:?}", l, (t.pt.x, t.pt.y), (q.x, q.y), path.windows(2).all(|w| w[0] == w[1] || self.chk.segment_static_ok(p, l, w[0], w[1], net)), c, c.as_ref().and_then(|c| self.conflict_net(c)));
                        }
                    }
                }
            }
        }
        out
    }

    /// One connection of one net by C's lattice A* on a window around its terminals (strict, vias allowed, against
    /// everything in the checker): the track pieces (layer, points from t0 to t1) and vias.
    #[allow(clippy::type_complexity)]
    fn astar_conn(&mut self, job: &PairJob, is_p: bool, t0: &Term, t1: &Term, pops: &mut usize) -> Option<(Vec<(LayerId, Vec<Pt>)>, Vec<(SpanId, Pt)>)> {
        let net = if is_p { job.p } else { job.n };
        let pid: Vec<Option<ProfId>> = job.geo.iter().map(|g| g.map(|g| g.pid(is_p))).collect();
        let layers: Vec<LayerId> = self.sig.iter().copied().filter(|&l| pid[l as usize].is_some()).collect();
        let g = &self.lat;
        let m = (0.5 * dlen(t0.pt, t1.pt)).clamp(2_000_000.0, 10_000_000.0) as i64;
        let ix0 = g.floor_ix(t0.pt.x.min(t1.pt.x) - m).max(0);
        let iy0 = g.floor_iy(t0.pt.y.min(t1.pt.y) - m).max(0);
        let ix1 = (g.floor_ix(t0.pt.x.max(t1.pt.x) + m) + 1).min(g.nx as i64 - 1);
        let iy1 = (g.floor_iy(t0.pt.y.max(t1.pt.y) + m) + 1).min(g.ny as i64 - 1);
        if ix1 < ix0 || iy1 < iy0 {
            return None;
        }
        let (nx, ny) = ((ix1 - ix0 + 1) as u32, (iy1 - iy0 + 1) as u32);
        if nx as u64 * ny as u64 * g.nl as u64 > SN_MAX_NODES {
            return None;
        }
        let loc = Lattice { origin: g.pos(ix0 as u32, iy0 as u32), pitch: g.pitch, nx, ny, nl: g.nl };
        let src = self.sn_access(&loc, &pid, net, t0);
        let tgt = self.sn_access(&loc, &pid, net, t1);
        if self.dbg {
            eprintln!("  astar {} net {}: window {}x{} access {} / {}", if is_p { "P" } else { "N" }, net, nx, ny, src.len(), tgt.len());
        }
        if src.is_empty() || tgt.is_empty() {
            return None;
        }
        let ep = |v: &[(u32, f32, Vec<Pt>)]| v.iter().enumerate().map(|(i, x)| Endpoint { node: x.0, cost: x.1, tag: i as u32 }).collect::<Vec<_>>();
        let (sources, targets) = (ep(&src), ep(&tgt));
        let mut hb = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
        for x in &tgt {
            let (a, b) = loc.xy_of(x.0);
            hb = (hb.0.min(a as i64), hb.1.min(b as i64), hb.2.max(a as i64), hb.3.max(b as i64));
        }
        let hist = vec![0f32; loc.len()];
        let mut orc = NetOrc { chk: &*self.chk, lat: &loc, net, pid: &pid, spans: &self.sn_spans, seg_c: HashMap::new(), via_c: HashMap::new() };
        let spec = Spec {
            sources: &sources,
            targets: &targets,
            hboxes: &[hb],
            strict: true,
            pres_fac: 0.0,
            hist: &hist,
            via_cost: Some((self.via_cost / loc.pitch as f64) as f32),
            via_layers: &layers,
            window: (0, 0, nx as i64 - 1, ny as i64 - 1),
            max_pops: self.sn_pops,
            hweight: 1.0,
            guide: None,
            via_chain: false,
        };
        let mut a = Astar::new(loc.len(), false);
        let found = a.search(&loc, &spec, &mut orc);
        *pops += a.total_pops as usize;
        let f = found?;
        let mut pieces: Vec<(LayerId, Vec<Pt>)> = Vec::new();
        let mut vias: Vec<(SpanId, Pt)> = Vec::new();
        let mut cur = loc.layer_of(f.nodes[0]);
        let mut pts: Vec<Pt> = src[f.src_tag as usize].2.clone();
        for w in f.nodes.windows(2) {
            let l2 = loc.layer_of(w[1]);
            if l2 != cur {
                let p = loc.node_pos(w[0]);
                let span = (*orc.via_c.get(&(w[0], l2))?)?;
                pieces.push((cur, simplify(&pts)));
                vias.push((span, p));
                cur = l2;
                pts = vec![p];
            } else {
                pts.push(loc.node_pos(w[1]));
            }
        }
        let mut ts = tgt[f.tgt_tag as usize].2.clone();
        ts.reverse();
        pts.extend(ts.into_iter().skip(1));
        pieces.push((cur, simplify(&pts)));
        pieces.retain(|(_, p)| p.len() >= 2);
        Some((pieces, vias))
    }

    /// Commit (temporarily) one net's single-net pieces and vias; returns the item ids.
    fn sn_commit(&mut self, job: &PairJob, is_p: bool, ps: &[(LayerId, Vec<Pt>)], vs: &[(SpanId, Pt)], pieces: &mut Pieces, vias: &mut PVias) -> Vec<ItemId> {
        let net = if is_p { job.p } else { job.n };
        let mut ids = Vec::new();
        for (l, path) in ps {
            let pid = job.geo[*l as usize].unwrap().pid(is_p);
            for w in path.windows(2) {
                if w[0] != w[1] {
                    ids.push(self.chk.add_segment(pid, *l, w[0], w[1], net, "-"));
                }
            }
            pieces.push((is_p, *l, path.clone()));
        }
        for &(s, p) in vs {
            if let Some(id) = self.chk.add_via(s, p, net, "-") {
                ids.push(id);
            }
            vias.push((is_p, s, p));
        }
        ids
    }

    /// Single-net fallback for one connection of the pair: P then N by `astar_conn` (N first if that fails).
    fn astar_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2], pops: &mut usize) -> Option<(Pieces, PVias, Vec<i64>)> {
        for order in [[true, false], [false, true]] {
            let mut pieces: Pieces = Vec::new();
            let mut vias: PVias = Vec::new();
            let mut tmp: Vec<ItemId> = Vec::new();
            let mut ok = true;
            for is_p in order {
                let (t0, t1) = if is_p { (&seg[0].0, &seg[1].0) } else { (&seg[0].1, &seg[1].1) };
                match self.astar_conn(job, is_p, t0, t1, pops) {
                    Some((ps, vs)) => tmp.extend(self.sn_commit(job, is_p, &ps, &vs, &mut pieces, &mut vias)),
                    None => {
                        ok = false;
                        break;
                    }
                }
            }
            for id in tmp {
                self.chk.remove(id);
            }
            if ok {
                let sides = vec![0; pieces.len()];
                return Some((pieces, vias, sides));
            }
        }
        None
    }

    /// A pair routed as two single-net chains (`job.chains`): every consecutive terminal pair of P, then of N.
    fn single_chains(&mut self, job: &PairJob, pops: &mut usize) -> Option<(Pieces, PVias, Vec<i64>)> {
        let mut pieces: Pieces = Vec::new();
        let mut vias: PVias = Vec::new();
        let mut tmp: Vec<ItemId> = Vec::new();
        let mut ok = true;
        'nets: for (ci, is_p) in [(0usize, true), (1, false)] {
            for w in job.chains[ci].windows(2) {
                match self.astar_conn(job, is_p, &w[0], &w[1], pops) {
                    Some((ps, vs)) => tmp.extend(self.sn_commit(job, is_p, &ps, &vs, &mut pieces, &mut vias)),
                    None => {
                        ok = false;
                        break 'nets;
                    }
                }
            }
        }
        for id in tmp {
            self.chk.remove(id);
        }
        if !ok {
            return None;
        }
        let sides = vec![0; pieces.len()];
        Some((pieces, vias, sides))
    }

    /// Block the lattice nodes within one centre distance s of segment a-b on layer l (255: every signal layer).
    fn block_near(&mut self, job: &PairJob, l: LayerId, a: Pt, b: Pt) {
        let r = job.geo.iter().flatten().map(|g| g.s()).max().unwrap_or(0) as f64;
        let ri = r.ceil() as i64;
        let (x0, y0) = (self.lat.floor_ix(a.x.min(b.x) - ri), self.lat.floor_iy(a.y.min(b.y) - ri));
        let (x1, y1) = (self.lat.floor_ix(a.x.max(b.x) + ri) + 1, self.lat.floor_iy(a.y.max(b.y) + ri) + 1);
        let layers: Vec<LayerId> = if l == 255 { self.sig.clone() } else { vec![l] };
        let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
        let ll = dx * dx + dy * dy;
        for iy in y0..=y1 {
            for ix in x0..=x1 {
                if !self.lat.valid(ix, iy) {
                    continue;
                }
                let q = self.lat.pos(ix as u32, iy as u32);
                let t = if ll > 0.0 { (((q.x - a.x) as f64 * dx + (q.y - a.y) as f64 * dy) / ll).clamp(0.0, 1.0) } else { 0.0 };
                let (px, py) = (a.x as f64 + t * dx, a.y as f64 + t * dy);
                if ((q.x as f64 - px).powi(2) + (q.y as f64 - py).powi(2)).sqrt() <= r {
                    for &ly in &layers {
                        self.blocked.insert(self.lat.node(ly, ix as u32, iy as u32));
                    }
                }
            }
        }
    }

    /// (b): the extra pads of merged terminal nodes (`same_node`: stacked alternative footprints such as H37
    /// C36/C37 under C38/C39, a termination pad under a ball, an ESD array under a connector) joined to the node's
    /// first pad, where the pair's copper and kept escapes leave the two apart under KiCad's connectivity rules
    /// (`length::pad_components`). Candidates, in order:
    /// 1. a via in the pads (at the extra pad's centre, the first pad's, or their midpoint; the fewest-layer span
    ///    that reaches both pads' layers), which adds no track;
    /// 2. a partner stub (the other net's) mirrored across the perpendicular bisector of the two extra pads, then
    ///    the same stub moved by the offset between them. Mirrored stubs of a P/N footprint run apart (or as a pair)
    ///    and have equal lengths; moved ones run side by side at the pads' pitch, which KiCad counts as coupled;
    /// 3. a single-net stub (`astar_conn`, vias allowed) to the first pad, else to one of the net's three nearest
    ///    kept escape vias within 2 mm.
    /// A candidate must be legal and join the two. The first that adds no out-of-window coupling (the pair's gap
    /// count, `measure_inner`) is kept, else the first legal one: the pad is then connected and the gap rule pays.
    /// After a stub is kept, a partner stub that added coupling or came from A* is replaced by this one mirrored
    /// back, where that is legal, joins, and adds no out-of-window coupling.
    /// The stubs are emitted and added to `em`. Returns (extra pads apart, joined, out-of-window couplings the stubs
    /// add, the stubs' pieces, their vias).
    fn stubs(&mut self, job: &PairJob, human: &Routes, esc_ids: &HashMap<usize, ItemId>, em: &mut Emitted, pops: &mut usize) -> (usize, usize, usize, Pieces, PVias) {
        struct Stub {
            is_p: bool,
            x: PadId,
            rep: PadId,
            em: Emitted,
            pieces: Pieces,
            vias: PVias,
            astar: bool,
            loud: bool,
        }
        let sigl: LayerSet = self.sig.iter().fold(0, |m, &x| m | layer_bit(x));
        let mut need = 0;
        // are x and rep of `net` joined by the escapes and `all`?
        let joined = |me: &Self, all: &Emitted, net: NetId, x: PadId, rep: PadId| -> bool {
            let mut r = Routes::new(me.chk.board.hash, "pair");
            for &ti in &job.esc_t {
                r.tracks.push(human.tracks[ti].clone());
            }
            r.tracks.extend(all.tracks.iter().cloned());
            for &vi in &job.esc_v {
                r.vias.push(human.vias[vi].clone());
            }
            r.vias.extend(all.vias.iter().cloned());
            let bd = &me.chk.board;
            let comp = length::pad_components(bd, &r, net);
            let pads = &bd.net_pads[net as usize];
            let ci = |q: PadId| pads.iter().position(|&z| z == q).map(|i| comp[i]);
            ci(x) == ci(rep)
        };
        // `base`, the kept stubs but `skip`, and `more`, as one Emitted (copies)
        let union = |base: &Emitted, done: &[Stub], skip: Option<usize>, more: Option<&Emitted>| -> Emitted {
            let mut u = Emitted { tracks: base.tracks.clone(), vias: base.vias.clone(), ids: base.ids.clone(), vids: base.vids.clone(), ..Default::default() };
            let rest = done.iter().enumerate().filter(|&(k, _)| Some(k) != skip).map(|(_, s)| &s.em);
            for e in rest.chain(more) {
                u.tracks.extend(e.tracks.iter().cloned());
                u.vias.extend(e.vias.iter().cloned());
                u.ids.extend(e.ids.iter().copied());
                u.vids.extend(e.vids.iter().copied());
            }
            u
        };
        // a stub moved by d onto the other net
        let moved = |pc: &Pieces, vs: &PVias, d: Pt, is_p: bool| -> (Pieces, PVias) {
            (pc.iter().map(|(_, l, pts)| (is_p, *l, pts.iter().map(|&q| add(q, d)).collect())).collect(), vs.iter().map(|&(_, s, q)| (is_p, s, add(q, d))).collect())
        };
        // a stub mirrored across the perpendicular bisector of a -> b (a goes to b) onto the other net
        let mirror = |pc: &Pieces, vs: &PVias, a: Pt, b: Pt, is_p: bool| -> Option<(Pieces, PVias)> {
            let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
            let l2 = dx * dx + dy * dy;
            if l2 < 1.0 {
                return None;
            }
            let (mx, my) = ((a.x + b.x) as f64 / 2.0, (a.y + b.y) as f64 / 2.0);
            let f = |q: Pt| {
                let t = ((q.x as f64 - mx) * dx + (q.y as f64 - my) * dy) / l2;
                Pt::new((q.x as f64 - 2.0 * t * dx).round() as i64, (q.y as f64 - 2.0 * t * dy).round() as i64)
            };
            Some((pc.iter().map(|(_, l, pts)| (is_p, *l, pts.iter().map(|&q| f(q)).collect())).collect(), vs.iter().map(|&(_, s, q)| (is_p, s, f(q))).collect()))
        };
        let net_of = |is_p: bool| if is_p { job.p } else { job.n };
        let bad_none = self.measure_inner(job, em, human, esc_ids).1;
        let mut done: Vec<Stub> = Vec::new();
        for &(is_p, x, rep) in &job.extra {
            let net = net_of(is_p);
            let cur = union(em, &done, None, None);
            if joined(self, &cur, net, x, rep) {
                continue;
            }
            need += 1;
            if self.dbg {
                let bd = &self.chk.board;
                let d = |q: PadId| {
                    let pd = &bd.pads[q as usize];
                    format!("{}-{} ({},{}) layers {:#x} conn {:#x}", bd.fps[pd.fp as usize].reference, pd.num, pd.pos.x, pd.pos.y, pd.layers, pd.conn_layers())
                };
                eprintln!("  stub: net {} extra {} apart from {} (escape items {}+{})", net, d(x), d(rep), job.esc_t.len(), job.esc_v.len());
            }
            let bad0 = self.measure_inner(job, &cur, human, esc_ids).1;
            let (t0, t1, spans) = {
                let bd = &self.chk.board;
                let term = |q: PadId| {
                    let pd = &bd.pads[q as usize];
                    let cl = pd.conn_layers() & sigl;
                    Term { pt: pd.pos, layers: if cl != 0 { cl } else { pd.layers & sigl }, pad: Some(q), arr: None, dir: None }
                };
                let (t0, t1) = (term(x), term(rep));
                let spans: Vec<SpanId> = self.sn_spans.iter().copied().filter(|&s| {
                    let sl = bd.spans[s as usize].layers();
                    sl & t0.layers != 0 && sl & t1.layers != 0
                }).collect();
                (t0, t1, spans)
            };
            let mid = Pt::new((t0.pt.x + t1.pt.x) / 2, (t0.pt.y + t1.pt.y) / 2);
            // 1. vias in the pads, 2. the partner stubs mirrored, then moved; 3. (below, lazily) A*
            let mut cands: Vec<(Pieces, PVias, bool)> = Vec::new();
            for c in [t0.pt, t1.pt, mid] {
                for &s in &spans {
                    if self.chk.via_rule(net, s, c).is_some() {
                        cands.push((Vec::new(), vec![(is_p, s, c)], false));
                    }
                }
            }
            for s in done.iter().filter(|s| s.is_p != is_p) {
                let a = self.chk.board.pads[s.x as usize].pos;
                if let Some((pc, vs)) = mirror(&s.pieces, &s.vias, a, t0.pt, is_p) {
                    cands.push((pc, vs, false));
                }
                let (pc, vs) = moved(&s.pieces, &s.vias, sub(t0.pt, a), is_p);
                cands.push((pc, vs, false));
            }
            // 3. A* to the node's first pad, else to the nearest kept escape vias of the net (a ball's escape via is
            // on every layer)
            let mut targets: Vec<Term> = vec![t1.clone()];
            {
                let bd = &self.chk.board;
                let mut ev: Vec<(f64, Term)> = job
                    .esc_v
                    .iter()
                    .map(|&vi| &human.vias[vi])
                    .filter(|v| v.net == net && dlen(v.p, t0.pt) <= 2_000_000.0)
                    .map(|v| (dlen(v.p, t0.pt), Term { pt: v.p, layers: bd.spans[v.span as usize].layers() & sigl, pad: None, arr: None, dir: None }))
                    .collect();
                // PE1 (ball mode): no kept escapes; the pair's own vias of the net
                if self.pe.is_some() {
                    ev.extend(
                        em.vias
                            .iter()
                            .filter(|v| v.net == net && dlen(v.p, t0.pt) <= 2_000_000.0)
                            .map(|v| (dlen(v.p, t0.pt), Term { pt: v.p, layers: bd.spans[v.span as usize].layers() & sigl, pad: None, arr: None, dir: None })),
                    );
                }
                ev.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
                targets.extend(ev.into_iter().take(3).map(|x| x.1));
            }
            let mut got: Option<(Emitted, Pieces, PVias, bool, bool)> = None;
            let mut first: Option<(Pieces, PVias, bool)> = None;
            let (mut ci, mut ti) = (0, 0);
            loop {
                if ci == cands.len() {
                    if ti == targets.len() {
                        break;
                    }
                    ti += 1;
                    if let Some((ps, vs)) = self.astar_conn(job, is_p, &t0, &targets[ti - 1], pops) {
                        cands.push((ps.into_iter().map(|(l, pts)| (is_p, l, pts)).collect(), vs.into_iter().map(|(s, p)| (is_p, s, p)).collect(), true));
                    }
                    continue;
                }
                let (pc, vs, ast) = cands[ci].clone();
                ci += 1;
                if self.dbg {
                    eprintln!("  stub cand {} (A* {}): pieces {:?} vias {:?}", ci - 1, ast, pc.iter().map(|(_, l, p)| (*l, p.clone())).collect::<Vec<_>>(), vs.iter().map(|&(_, s, p)| (s, p)).collect::<Vec<_>>());
                }
                let Some(e) = self.emit(job, &pc, &vs) else {
                    if self.dbg {
                        eprintln!("    illegal");
                    }
                    continue;
                };
                let all = union(&cur, &[], None, Some(&e));
                if !joined(self, &all, net, x, rep) {
                    if self.dbg {
                        eprintln!("    legal, not joined");
                    }
                    self.unemit(&e);
                    continue;
                }
                let bad = self.measure_inner(job, &all, human, esc_ids).1;
                if self.dbg {
                    eprintln!("    legal, joined, gap count {} (before {})", bad, bad0);
                }
                if bad <= bad0 {
                    got = Some((e, pc, vs, ast, false));
                    break;
                }
                self.unemit(&e);
                if first.is_none() {
                    first = Some((pc, vs, ast));
                }
            }
            if got.is_none() {
                if let Some((pc, vs, ast)) = first {
                    if let Some(e) = self.emit(job, &pc, &vs) {
                        got = Some((e, pc, vs, ast, true));
                    }
                }
            }
            let Some((e, pieces, vias, astar, loud)) = got else { continue };
            if self.dbg {
                eprintln!("  stub: net {} joined by {} ({} pieces, {} vias){}", net, if vias.len() == 1 && pieces.is_empty() { "a via in the pads" } else if astar { "A*" } else { "a partner stub" }, pieces.len(), vias.len(), if loud { ", adds out-of-window coupling" } else { "" });
            }
            done.push(Stub { is_p, x, rep, em: e, pieces, vias, astar, loud });
            let j = done.len() - 1;
            // partner stubs that added coupling or came from A*: this one mirrored back
            for k in 0..j {
                if done[k].is_p == is_p || !(done[k].loud || done[k].astar) {
                    continue;
                }
                let a = self.chk.board.pads[done[k].x as usize].pos;
                let Some((pc2, vs2)) = mirror(&done[j].pieces, &done[j].vias, t0.pt, a, done[k].is_p) else { continue };
                let bad_now = self.measure_inner(job, &union(em, &done, None, None), human, esc_ids).1;
                let others = union(em, &done, Some(k), None);
                let (nk, xk, rk) = (net_of(done[k].is_p), done[k].x, done[k].rep);
                self.unemit(&done[k].em);
                let mut taken = None;
                if let Some(e2) = self.emit(job, &pc2, &vs2) {
                    let all = union(&others, &[], None, Some(&e2));
                    if joined(self, &all, nk, xk, rk) && self.measure_inner(job, &all, human, esc_ids).1 <= bad_now {
                        taken = Some(e2);
                    } else {
                        self.unemit(&e2);
                    }
                }
                match taken {
                    Some(e2) => {
                        done[k].em = e2;
                        done[k].pieces = pc2;
                        done[k].vias = vs2;
                        done[k].astar = false;
                        done[k].loud = false;
                    }
                    None => done[k].em = self.reemit(&done[k].em),
                }
            }
        }
        let made = done.len();
        let bad_all = self.measure_inner(job, &union(em, &done, None, None), human, esc_ids).1;
        let (mut all_p, mut all_v): (Pieces, PVias) = (Vec::new(), Vec::new());
        for s in done {
            em.tracks.extend(s.em.tracks);
            em.vias.extend(s.em.vias);
            em.ids.extend(s.em.ids);
            em.vids.extend(s.em.vids);
            all_p.extend(s.pieces);
            all_v.extend(s.vias);
        }
        (need, made, bad_all.saturating_sub(bad_none), all_p, all_v)
    }
    /// Route one pair (every connection in chain order); on success its copper stays in the checker.
    fn route(&mut self, job: &PairJob, human: &Routes, esc_ids: &HashMap<usize, ItemId>) -> (PairStat, Option<Emitted>) {
        let t0 = Instant::now();
        let mut st = PairStat { p: job.p, n: job.n, unc_max: job.rules.unc_max, skew_max: job.rules.skew_max, human_vias: job.human_vias, hesc: job.esc_t.len() + job.esc_v.len(), class_gap: job.rules.class_gap_only, ..Default::default() };
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        self.sdiag = [0; 3];
        self.p2_diag = [0; 3];
        self.tunerej = [0; 4];
        // A15: the net-class geometry where it gives a port at every end, else the human's own widths and gaps
        let jh;
        let job = match &job.geo_h {
            Some(gh) if job.single.is_none() && !self.ports_everywhere(job) => {
                jh = PairJob { geo: gh.clone(), geo_h: None, ..job.clone() };
                st.hgeo = true;
                &jh
            }
            _ => job,
        };
        let mut all_p: Pieces = Vec::new();
        let mut all_v: PVias = Vec::new();
        let mut sides: Vec<i64> = Vec::new();
        let mut ems: Vec<Emitted> = Vec::new();
        let mut fail: Option<String> = None;
        let retries = 4;
        let mut fallbacks = 0;
        // PE1 (ball mode): the pair's own balls need no via site while it is routed; per connection the letters of
        // its two ends (array ends only are reported)
        let pe_on = self.pe.is_some();
        if let Some(pe) = self.pe.as_mut() {
            pe.cur = (job.p, job.n);
        }
        let mut seg_l: Vec<[char; 2]> = vec![['-'; 2]; job.segs.len()];
        if let Some(why) = &job.single {
            let mut pops = 0;
            let ta = Instant::now();
            let r = self.single_chains(job, &mut pops);
            self.prof.astar_s += ta.elapsed().as_secs_f64();
            st.pops += pops;
            match r.and_then(|(p, v, s)| self.emit(job, &p, &v).map(|em| (em, p, v, s))) {
                Some((em, p, v, s)) => {
                    st.astar += 1;
                    ems.push(em);
                    all_p.extend(p);
                    all_v.extend(v);
                    sides.extend(s);
                }
                None => fail = Some(format!("{}+single", why)),
            }
            st.cfail = why.clone();
        }
        'segs: for (si, seg) in job.segs.iter().enumerate() {
            // the caches saw the pair's earlier connections as absent: drop them
            self.seg_cache.clear();
            self.via_cache.clear();
            self.vleg_cache.borrow_mut().clear();
            self.blocked.clear();
            self.blocked_vias.clear();
            // P2: the gap re-search's blocked pieces, on every connection
            for (l, a, b) in self.gap_block.clone() {
                self.block_near(job, l, a, b);
            }
            // P2: the connection's budget, with what the kept escapes and the earlier connections already use
            self.u_budget = None;
            if self.p2 && (job.rules.unc_max.is_some() || job.rules.skew_max.is_some()) {
                let mut so_far = Emitted::default();
                for e in &ems {
                    so_far.tracks.extend(e.tracks.iter().cloned());
                    so_far.vias.extend(e.vias.iter().cloned());
                    so_far.ids.extend(e.ids.iter().copied());
                    so_far.vids.extend(e.vids.iter().copied());
                }
                let (uh, us) = self.unc_parts(job, &so_far, human, esc_ids);
                let lim = match job.rules.unc_max {
                    Some(um) if self.p2_refuse => P2_BUDGET * um as f64,
                    _ => f64::INFINITY,
                };
                self.u_budget = Some((lim, uh, us));
                if self.dbg {
                    eprintln!("  p2 seg {}: limit {:.0}, half-sum uncoupled so far {:.0}, track skew so far {:.0}", si, lim, uh, us);
                }
            }
            let mut why = String::new();
            // PE1: the class pair from the balls is not tried at an array end whose shallower ball is deeper than
            // ring 1 (no class pair passes a gate there)
            let has_arr = pe_on && seg.iter().any(|t| t.0.arr.is_some() || t.1.arr.is_some());
            let deep = has_arr && (0..2).any(|e| self.arr_end(&seg[e].0, &seg[e].1).is_some_and(|(_, d)| d > 1));
            if deep {
                why = "deep".into();
            }
            for attempt in 0..=retries {
                if deep {
                    break;
                }
                let mut pops = 0;
                let r = self.route_seg(job, seg, &mut pops);
                st.pops += pops;
                match r {
                    Ok((p, v, s)) => match self.emit(job, &p, &v) {
                        Some(em) => {
                            seg_l[si] = ['0'; 2];
                            ems.push(em);
                            all_p.extend(p);
                            all_v.extend(v);
                            sides.extend(s);
                            continue 'segs;
                        }
                        None => {
                            // the realised pair hit copper the search could not see (mostly its own: a fold of the
                            // path): keep the centreline away from the failing item and search again
                            why = "emit".into();
                            let Some((l, a, b)) = self.last_bad.take() else { break };
                            if attempt == retries {
                                break;
                            }
                            if l == 255 {
                                self.blocked_vias.push(a);
                            }
                            self.block_near(job, l, a, b);
                        }
                    },
                    Err(e) => {
                        why = e;
                        break;
                    }
                }
            }
            self.blocked.clear();
            self.blocked_vias.clear();
            if st.cfail.is_empty() {
                st.cfail = if job.segs.len() > 1 { format!("seg{}:{}", si, why) } else { why.clone() };
            }
            // the uncoupled fallback, emitted
            let fallback = |me: &mut Self| -> Option<(Emitted, Pieces, PVias, Vec<i64>)> {
                let tu = Instant::now();
                let ru = me.uncoupled_seg(job, seg);
                me.prof.uncoupled_s += tu.elapsed().as_secs_f64();
                let (p, v, s) = ru?;
                me.emit(job, &p, &v).map(|em| (em, p, v, s))
            };
            // M1 (default on; PCBR_PAIR_DOGBONE=0: off): the coupled search again from a via pair at each single-layer pad end
            // (cfail keeps the pad-port failure; dgb counts the connections made this way). In the first of two
            // passes a pop-capped connection gets a dogbone only where its fallback stands: without one the pair
            // comes back with the full pop limit, as it does with the switch off.
            // P1 (PCBR_PAIR_VTERM=1): where M1 makes nothing, the via-terminal search (`vterm_seg`), in the same slot
            // PE1 (ball mode): the escapes (`escape_seg`) first in this slot, under the same first-pass rule; the exact
            // retry gets them too (they replace the class pair at the balls, not a second way to it)
            let defer = (self.dogbone || self.vterm || pe_on) && self.dgb_defer && why.contains("pops");
            let mut fb = if defer { fallback(self) } else { None };
            if ((self.dogbone || self.vterm) && self.dgb_allowed || has_arr) && (!defer || fb.is_some()) {
                if let Some((em, ..)) = &fb {
                    self.unemit(em);
                }
                // (not where the coupled search is not repeated: pass 2's pop cap 1)
                if has_arr && self.max_pops > 1 {
                    let mut pops = 0;
                    let mut lt = ['0'; 2];
                    let r = self.escape_seg(job, seg, &mut pops, &mut st, &mut lt);
                    st.pops += pops;
                    if let Some((p, v, s)) = r {
                        if let Some(em) = self.emit(job, &p, &v) {
                            seg_l[si] = lt;
                            ems.push(em);
                            all_p.extend(p);
                            all_v.extend(v);
                            sides.extend(s);
                            continue 'segs;
                        }
                    }
                }
                if self.dogbone && self.dgb_allowed {
                    let mut pops = 0;
                    let td = Instant::now();
                    let r = self.dogbone_seg(job, seg, &mut pops, &mut st);
                    self.prof.search_s += td.elapsed().as_secs_f64();
                    st.pops += pops;
                    if let Some((p, v, s)) = r {
                        if let Some(em) = self.emit(job, &p, &v) {
                            st.dgb_ok += 1;
                            seg_l[si] = ['0'; 2];
                            ems.push(em);
                            all_p.extend(p);
                            all_v.extend(v);
                            sides.extend(s);
                            continue 'segs;
                        }
                    }
                }
                if self.vterm && self.dgb_allowed {
                    let mut pops = 0;
                    let td = Instant::now();
                    let r = self.vterm_seg(job, seg, retries, &mut pops, &mut st);
                    self.prof.search_s += td.elapsed().as_secs_f64();
                    st.pops += pops;
                    if let Some((em, p, v, s)) = r {
                        st.vt_ok += 1;
                        seg_l[si] = ['0'; 2];
                        ems.push(em);
                        all_p.extend(p);
                        all_v.extend(v);
                        sides.extend(s);
                        continue 'segs;
                    }
                }
                if let Some((em, p, v, s)) = fb.take() {
                    fb = Some((self.reemit(&em), p, v, s));
                }
            }
            if !defer {
                fb = fallback(self);
            }
            if let Some((em, p, v, s)) = fb {
                fallbacks += 1;
                ems.push(em);
                all_p.extend(p);
                all_v.extend(v);
                sides.extend(s);
                continue 'segs;
            }
            let mut pops = 0;
            let ta = Instant::now();
            let r = if self.allow_astar { self.astar_seg(job, seg, &mut pops) } else { None };
            self.prof.astar_s += ta.elapsed().as_secs_f64();
            st.pops += pops;
            if let Some((p, v, s)) = r {
                if let Some(em) = self.emit(job, &p, &v) {
                    st.astar += 1;
                    ems.push(em);
                    all_p.extend(p);
                    all_v.extend(v);
                    sides.extend(s);
                    continue 'segs;
                }
            }
            fail = Some(if job.segs.len() > 1 { format!("seg{}:{}", si, why) } else { why });
            break 'segs;
        }
        st.fallbacks = fallbacks;
        if pe_on {
            for (si, seg) in job.segs.iter().enumerate() {
                for e in 0..2 {
                    if seg[e].0.arr.is_some() || seg[e].1.arr.is_some() {
                        st.esc.push(seg_l[si][e]);
                        st.esc_arr.push(seg[e].0.arr.or(seg[e].1.arr).unwrap_or(0) as u32);
                    }
                }
            }
            if fail.is_some() {
                st.esc = "-".repeat(st.esc.len());
            }
            if !st.esc_fail.is_empty() {
                st.cfail = format!("esc:{}", st.esc_fail);
            }
        }
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        self.blocked.clear();
            self.blocked_vias.clear();
        if let Some(f) = fail {
            for em in &ems {
                self.unemit(em);
            }
            st.status = f;
            st.seconds = t0.elapsed().as_secs_f64();
            return (st, None);
        }
        let mut em = Emitted::default();
        for e in ems {
            em.tracks.extend(e.tracks);
            em.vias.extend(e.vias);
            em.ids.extend(e.ids);
            em.vids.extend(e.vids);
        }
        // (b) PCBR_PAIR_STUBS=1: the extra pads of merged terminal nodes joined to their node before the pair is
        // measured. Skew tuning works on the pair's own pieces and re-emits the stubs unchanged with them.
        let (mut stub_p, mut stub_v): (Pieces, PVias) = (Vec::new(), Vec::new());
        if self.stubs_on && !job.extra.is_empty() {
            let mut pops = 0;
            let (need, made, gap, sp, sv) = self.stubs(job, human, esc_ids, &mut em, &mut pops);
            st.pops += pops;
            (st.stub_need, st.stub_ok, st.stub_gap) = (need, made, gap);
            (stub_p, stub_v) = (sp, sv);
        }
        let with_stubs = |p: &Pieces, v: &PVias| -> (Pieces, PVias) { (p.iter().chain(stub_p.iter()).cloned().collect(), v.iter().chain(stub_v.iter()).copied().collect()) };
        let (mut unc, mut gbad, mut skew, mut len) = self.measure(job, &em, human, esc_ids);
        if self.dbg {
            eprintln!("  measured before skew tuning: unc {} skew {} gap_bad {}", unc, skew, gbad);
        }
        let (mut nb, mut nacc) = (0, 0);
        // the store: the pieces of the skew device kept, if any
        let mut tuned: Option<Pieces> = None;
        if let Some(tol) = job.rules.skew_max {
            if skew.abs() as f64 > 0.8 * tol as f64 {
                let short_is_p = skew < 0;
                let need = skew.abs() as f64 - 0.25 * tol as f64;
                // accordions on the short track's uncoupled segments first (they cost no uncoupled length), then
                // bumps; each kept only when the measure takes it (no new out-of-window coupling, budget kept)
                for method in 0..2 {
                    if method == 0 && !self.accordion_on {
                        continue;
                    }
                    let mut cnt = 0;
                    let tb = Instant::now();
                    let u_room = job.rules.unc_max.map_or(1e12, |m| ((m - unc) as f64 * 0.9).max(0.0));
                    let bp = if method == 0 { self.accordion(job, &all_p, short_is_p, need, u_room, &mut cnt) } else { self.bumps(job, &all_p, &sides, short_is_p, need, &mut cnt) };
                    self.prof.bumps_s += tb.elapsed().as_secs_f64();
                    let Some(np) = bp else { continue };
                    self.unemit(&em);
                    let (np2, nv2) = with_stubs(&np, &all_v);
                    if let Some(e2) = self.emit(job, &np2, &nv2) {
                        let m2 = self.measure(job, &e2, human, esc_ids);
                        let worse = m2.1 > gbad || job.rules.unc_max.is_some_and(|u| m2.0 > u && unc <= u);
                        if !worse {
                            em = e2;
                            (unc, gbad, skew, len) = m2;
                            if method == 0 {
                                nacc = cnt;
                            } else {
                                nb = cnt;
                            }
                            tuned = Some(np);
                            break;
                        }
                        self.unemit(&e2);
                    }
                    // not taken: the pair as it was
                    self.tunerej[3] += 1;
                    let (op2, ov2) = with_stubs(&all_p, &all_v);
                    match self.emit(job, &op2, &ov2) {
                        Some(e) => em = e,
                        None => {
                            st.status = "re-emit".into();
                            st.tunerej = self.tunerej;
                            st.seconds = t0.elapsed().as_secs_f64();
                            return (st, None);
                        }
                    }
                }
            }
        }
        (em.pieces, em.pvias, em.sides, em.stub_p, em.stub_v) = (tuned.unwrap_or(all_p), all_v, sides, stub_p, stub_v);
        st.routed = true;
        st.unc = unc;
        st.gap_bad = gbad;
        st.skew = skew;
        st.len = len;
        st.bumps = nb;
        st.acc = nacc;
        st.vias = em.vias.len() + job.esc_v.len();
        let unc_ok = job.rules.unc_max.map_or(true, |m| unc <= m);
        let skew_ok = job.rules.skew_max.map_or(true, |m| skew.abs() <= m);
        st.clean = unc_ok && skew_ok && gbad == 0;
        st.status = if st.clean { "clean".into() } else { format!("dirty:unc{}:skew{}:gap{}", !unc_ok as u8, !skew_ok as u8, gbad) };
        st.tunerej = self.tunerej;
        st.seconds = t0.elapsed().as_secs_f64();
        (st, Some(em))
    }
}

// ---------------------------------------------------------------------------------------------- standalone driver

fn net_copper(human: &Routes, nn: usize) -> Vec<NetCopper> {
    let mut v: Vec<NetCopper> = (0..nn).map(|_| NetCopper { tracks: Vec::new(), vias: Vec::new() }).collect();
    for (i, t) in human.tracks.iter().enumerate() {
        if (t.net as usize) < nn {
            v[t.net as usize].tracks.push(i);
        }
    }
    for (i, x) in human.vias.iter().enumerate() {
        if (x.net as usize) < nn {
            v[x.net as usize].vias.push(i);
        }
    }
    v
}

/// The human's modal coupled gap of the pair per layer (length-weighted, 1 µm bins) inside the rule window.
fn human_gaps(chk: &mut Checker, human: &Routes, p: NetId, n: NetId, rules: &PairRules) -> Vec<Option<i64>> {
    let nl = chk.board.layers.len();
    let mut r = Routes::new(chk.board.hash, "h");
    for t in &human.tracks {
        if t.net == p || t.net == n {
            r.tracks.push(t.clone());
        }
    }
    if r.tracks.is_empty() {
        return vec![None; nl];
    }
    let eps = chk.board.rules.kicad_eps;
    let (ids, _) = chk.load_routes(&r);
    let d = length::diff_pair(&*chk, &r, &ids, p, n, None, eps);
    for id in ids {
        chk.remove(id);
    }
    let mut out = vec![None; nl];
    for (l, slot) in out.iter_mut().enumerate() {
        let (lo, _, hi) = rules.gap[l];
        let mut hist: HashMap<i64, i64> = HashMap::new();
        for c in d.coupled.iter().filter(|c| c.layer as usize == l) {
            if lo.is_some_and(|m| c.gap < m) || hi.is_some_and(|m| c.gap > m) {
                continue;
            }
            *hist.entry((c.gap + 500) / 1000).or_insert(0) += c.len_n;
        }
        *slot = hist.into_iter().max_by_key(|&(g, w)| (w, -g)).map(|(g, _)| g * 1000);
    }
    out
}

/// A net's pads as connection nodes: pads whose copper touches (or whose centres are within 0.3 mm, e.g. stacked
/// alternative footprints) are one node; the first pad represents it.
/// Two pads of a net are one terminal node: centres < 0.3 mm apart or copper touching (H38: a termination resistor
/// pad under the BGA ball, R94-1 0.175 mm from IC5-W2).
fn same_node(b: &Board, p: PadId, q: PadId) -> bool {
    let (a, c) = (&b.pads[p as usize], &b.pads[q as usize]);
    dlen(a.pos, c.pos) < 300_000.0
        || a.cu.iter().any(|&s| {
            c.cu.iter().any(|&t| {
                let (x, y) = (&b.statics[s as usize], &b.statics[t as usize]);
                x.layers & y.layers != 0 && shapes_touch(&x.shape, &y.shape)
            })
        })
}

/// H38 3:2 (default on; PCBR_PAIR_BRIDGE=0: off): a P-N bridge is a two-pad footprint with one pad on each net of the pair (a
/// termination resistor under a BGA). Where one of its pads is part of a merged node (`same_node`) and the other is a
/// node of its own, that one joins its own net's nearest other node within 1 mm, as an extra pad: the pair keeps one
/// node per terminal, and (b)'s stub (PCBR_PAIR_STUBS, default on) connects the pad. On the HT-P boards this is exactly H38's
/// R63, R64, R66, R67 and R95: the N pad is 0.056 mm from its ball, the P pad 0.33-0.38 mm (its other 55 bridges have
/// both pads merged, and H37's 10 neither).
fn bridge_join(b: &Board, fp_pads: &[Vec<PadId>], p: NetId, n: NetId, gp: &mut Vec<Vec<PadId>>, gn: &mut Vec<Vec<PadId>>) {
    fn join(b: &Board, lone: PadId, partner: PadId, g: &mut Vec<Vec<PadId>>, gpart: &[Vec<PadId>]) {
        if !gpart.iter().any(|gr| gr.len() > 1 && gr.contains(&partner)) {
            return;
        }
        let Some(li) = g.iter().position(|gr| gr.len() == 1 && gr[0] == lone) else { return };
        let pos = |x: PadId| b.pads[x as usize].pos;
        let best = g.iter().enumerate().filter(|&(i, _)| i != li).map(|(i, gr)| (dlen(pos(gr[0]), pos(lone)), i)).min_by(|a, c| a.0.partial_cmp(&c.0).unwrap());
        if let Some((d, i)) = best {
            if d <= 1_000_000.0 {
                g[i].push(lone);
                g.remove(li);
            }
        }
    }
    for f in fp_pads.iter().filter(|f| f.len() == 2) {
        let (na, nc) = (b.pads[f[0] as usize].net, b.pads[f[1] as usize].net);
        let (xp, xn) = if na == p && nc == n {
            (f[0], f[1])
        } else if na == n && nc == p {
            (f[1], f[0])
        } else {
            continue;
        };
        join(b, xp, xn, gp, gn);
        join(b, xn, xp, gn, gp);
    }
}

/// A net's pads as terminal nodes (`same_node`, transitively), each with its pads: the first pad represents the
/// node (it is the terminal), the others are its extra pads, joined to it by (b)'s stubs where the pair's copper does
/// not reach them.
fn pad_groups(b: &Board, pads: &[PadId]) -> Vec<Vec<PadId>> {
    let n = pads.len();
    let mut root: Vec<usize> = (0..n).collect();
    fn find(r: &mut [usize], i: usize) -> usize {
        let mut i = i;
        while r[i] != i {
            r[i] = r[r[i]];
            i = r[i];
        }
        i
    }
    for i in 0..n {
        for j in i + 1..n {
            if same_node(b, pads[i], pads[j]) {
                let (ri, rj) = (find(&mut root, i), find(&mut root, j));
                root[rj.max(ri)] = rj.min(ri);
            }
        }
    }
    // roots are the lowest index of their node, so each group starts with its representative
    let mut groups: Vec<Vec<PadId>> = Vec::new();
    let mut at: HashMap<usize, usize> = HashMap::new();
    for i in 0..n {
        let r = find(&mut root, i);
        let gi = *at.entry(r).or_insert_with(|| {
            groups.push(Vec::new());
            groups.len() - 1
        });
        groups[gi].push(pads[i]);
    }
    groups
}

/// Visiting order of one net's terminals: the shortest open path up to 6 points, else nearest neighbour from the
/// lowest-left point.
fn chain_order(pts: &[Pt]) -> Vec<usize> {
    if pts.len() <= 1 {
        return (0..pts.len()).collect();
    }
    if pts.len() <= 6 {
        return shortest_path_order(pts);
    }
    let start = (0..pts.len()).min_by_key(|&i| (pts[i].x, pts[i].y)).unwrap();
    let mut used = vec![false; pts.len()];
    used[start] = true;
    let mut out = vec![start];
    while out.len() < pts.len() {
        let c = pts[*out.last().unwrap()];
        let j = (0..pts.len()).filter(|&j| !used[j]).min_by(|&a, &b| dlen(c, pts[a]).partial_cmp(&dlen(c, pts[b])).unwrap()).unwrap();
        used[j] = true;
        out.push(j);
    }
    out
}

/// Visiting order of the points along the shortest open path (exhaustive; at most 6 points).
fn shortest_path_order(pts: &[Pt]) -> Vec<usize> {
    let k = pts.len();
    let mut perm: Vec<usize> = (0..k).collect();
    let mut best = (f64::MAX, perm.clone());
    loop {
        if perm[0] < perm[k - 1] {
            let c: f64 = perm.windows(2).map(|w| dlen(pts[w[0]], pts[w[1]])).sum();
            if c < best.0 {
                best = (c, perm.clone());
            }
        }
        // next permutation
        let Some(i) = (0..k - 1).rev().find(|&i| perm[i] < perm[i + 1]) else { break };
        let j = (i + 1..k).rev().find(|&j| perm[j] > perm[i]).unwrap();
        perm.swap(i, j);
        perm[i + 1..].reverse();
    }
    best.1
}

/// A15: the human's own track widths of the pair nets from a side file of `PAIRW <net> <layer> <width_nm>` lines
/// (py\pair_m5.py `human_widths`; for boards without PAIRGEO records), as `human_width_profiles`.
pub fn load_pair_widths(b: &mut Board, path: &str) -> Result<HashMap<(NetId, LayerId), ProfId>, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
    let mut items = Vec::new();
    for (ln, line) in text.lines().enumerate() {
        let t: Vec<&str> = line.split_whitespace().collect();
        if t.is_empty() || t[0] != "PAIRW" {
            continue;
        }
        let bad = || format!("{}:{}: bad PAIRW line", path, ln + 1);
        if t.len() < 4 {
            return Err(bad());
        }
        let net: NetId = t[1].parse().map_err(|_| bad())?;
        let layer: LayerId = t[2].parse().map_err(|_| bad())?;
        let w0: i64 = t[3].parse().map_err(|_| bad())?;
        if net as usize >= b.nets.len() || layer as usize >= b.layers.len() {
            return Err(bad());
        }
        items.push((net, layer, w0));
    }
    Ok(human_width_profiles(b, &items))
}

/// `PCBR_HUMAN_REF=1`: the measurement mode that may read human-derived data, the old behaviour. That data is A15's
/// widths and gaps (PAIRGEO records, a PAIRW side file, gaps measured on the human copper), the human's via count,
/// and "nothing to route" decided from the human copper. Off by default: the pair geometry comes from net classes,
/// DRU rules and the stackup only. (The kept array-ball escapes are human copper in both modes: a module test, not
/// a routing claim; replacing them is on the Fable queue.)
pub fn human_ref() -> bool {
    std::env::var("PCBR_HUMAN_REF").is_ok_and(|s| s == "1")
}

/// G1, the leak-free fallback geometry (review item 12): per diff-pair net and signal layer a profile at the
/// board's DRC minimum width of the net's class there (`dw_min`, at least `RULE min_track_width`), as
/// `human_width_profiles` makes it. The gap is set in `run_standalone`.
pub fn min_width_profiles(b: &mut Board) -> HashMap<(NetId, LayerId), ProfId> {
    let mut items = Vec::new();
    let w0 = b.rules.min_track_width.max(1);
    for &(p, n) in &b.diff_pairs {
        for &l in &b.signal_layers() {
            items.push((p, l, w0));
            items.push((n, l, w0));
        }
    }
    human_width_profiles(b, &items)
}

/// A15: the human's own track widths of the pair nets from the board's PAIRGEO records (FORMAT item 29; -1 = no
/// track of that net there), as `human_width_profiles`.
pub fn pairgeo_widths(b: &mut Board) -> HashMap<(NetId, LayerId), ProfId> {
    let mut items = Vec::new();
    for g in &b.pair_geo {
        let (p, n) = b.diff_pairs[g.dp];
        for (net, w) in [(p, g.wp), (n, g.wn)] {
            if w > 0 {
                items.push((net, g.layer, w));
            }
        }
    }
    human_width_profiles(b, &items)
}

/// Before the checker is built: each human width (net, layer, nm) is raised to the board's DRC minimum of the net's
/// class on that layer (`dw_min`) and to even nm, gets a profile of the net's class (the class's own clearance), and
/// the router window `w_min` of the class's rows on that layer comes down to it (never below that row's `dw_min`).
/// Returns the profile per (net, layer).
fn human_width_profiles(b: &mut Board, items: &[(NetId, LayerId, i64)]) -> HashMap<(NetId, LayerId), ProfId> {
    let mut out = HashMap::new();
    for &(net, layer, w0) in items {
        let Some(pid0) = b.default_profile(net, layer) else { continue };
        let cls = b.nets[net as usize].cls;
        let rows: Vec<usize> = b.track_rules_of[cls as usize].iter().copied().filter(|&i| b.track_rules[i].layers & layer_bit(layer) != 0).collect();
        let floor = rows.iter().map(|&i| b.track_rules[i].dw_min).max().unwrap_or(0);
        let mut w = w0.max(floor);
        w += w & 1;
        let clr = b.profiles[pid0 as usize].clr;
        let pid = match b.profiles.iter().position(|p| p.cls == cls && p.width == w && p.clr == clr) {
            Some(i) => i as ProfId,
            None => {
                b.profiles.push(crate::board::Profile { cls, width: w, clr });
                (b.profiles.len() - 1) as ProfId
            }
        };
        for &i in &rows {
            let r = &mut b.track_rules[i];
            if r.w_min > w {
                r.w_min = w.max(r.dw_min);
            }
        }
        out.insert((net, layer), pid);
    }
    out
}

/// The human's coupled gap of diff pair `dp` per layer from the board's PAIRGEO records, in 1 µm bins (bin x 1000,
/// as `human_gaps`); None where the board has no record or `gap` -1.
fn pairgeo_gaps(b: &Board, dp: usize) -> Vec<Option<i64>> {
    let mut out = vec![None; b.layers.len()];
    for g in b.pair_geo.iter().filter(|g| g.dp == dp && g.gap >= 0) {
        out[g.layer as usize] = Some((g.gap + 500) / 1000 * 1000);
    }
    out
}

/// Route every diff pair of the board that has a pair rule, alone on the bare board (array balls start from the
/// human's escapes). Returns the routes (our copper plus the kept escapes), a per-pair table and its text.
/// `hw`: the human's width profile per (net, layer) (`load_pair_widths`); empty = net-class geometry only.
pub fn run_standalone(chk: &mut Checker, human: &Routes, time_limit_s: f64, hw: &HashMap<(NetId, LayerId), ProfId>) -> (Routes, Vec<PairStat>, String) {
    let t0 = Instant::now();
    // X1 (PCBR_PAIR_ESC=x1, and under PE1; REVIEW_PAIR_ESC_B.md §5, CROSS_PAIR_ESC_A_on_B.md §3.2): no human copper
    // is read, and an array end takes its two balls as terminals like any pad end (M1's dogbone applies there).
    // Default `human`: today's code, array ends from the kept human escapes. (X1's commit dff700e named it `ball`.)
    // PE1 (PCBR_PAIR_ESC=ball): X1 plus the escape module (`esc`); the routes argument is a pre-route file whose
    // copper is fixed (main.rs refuses human copper, flag H) and whose LOPEN records go to the output.
    // PCBR_PAIR_ESC=x1: X1 alone (balls as terminals, the routes argument ignored), for comparisons.
    let mode = std::env::var("PCBR_PAIR_ESC").unwrap_or_default();
    let pe1 = mode == "ball";
    let ball = pe1 || mode == "x1";
    let no_copper = Routes::default();
    let pre: Option<&Routes> = if pe1 { Some(human) } else { None };
    let human: &Routes = if ball { &no_copper } else { human };
    let mut pe: Option<esc::Pe> = None;
    if let Some(pr) = pre {
        chk.load_routes(pr);
        pe = Some(esc::build(chk, &array_fps(&chk.board)));
    }
    // G1's gap floor (see geo_h below): PCBR_PAIR_G1GAP=old restores the old floor; PCBR_PAIR_G1GAP_LIST=1 lists
    // the pairs and layers whose G1 gap the new floor changes (stderr)
    let g1gap_old = std::env::var("PCBR_PAIR_G1GAP").is_ok_and(|s| s == "old");
    let g1gap_list = std::env::var("PCBR_PAIR_G1GAP_LIST").is_ok_and(|s| s == "1");
    // human-derived inputs only in the PCBR_HUMAN_REF=1 measurement mode
    let href = human_ref();
    let gap_human_first = href && std::env::var("PCBR_PAIR_GAP").is_ok_and(|s| s == "human");
    let nn = chk.board.nets.len();
    let nc = net_copper(human, nn);
    let arrays = array_fps(&chk.board);
    let sigl: LayerSet = chk.board.signal_layers().iter().fold(0, |m, &l| m | layer_bit(l));
    let mut jobs: Vec<PairJob> = Vec::new();
    let mut stats: Vec<PairStat> = Vec::new();
    let pairs = chk.board.diff_pairs.clone();
    // the human's gaps: the board's PAIRGEO records (FORMAT item 29) when it has them, else measured here
    let geo_rec = !chk.board.pair_geo.is_empty();
    let geo_check = href && std::env::var("PCBR_PAIR_GEO_CHECK").is_ok_and(|s| s == "1");
    // diagnostics: PCBR_PAIR_ONLY=<text> routes only the pairs whose P net name contains it
    let only = std::env::var("PCBR_PAIR_ONLY").ok();
    // H38 3:2 (default on since the pair_bridge set; PCBR_PAIR_BRIDGE=0: off): `bridge_join`
    let bridge = !std::env::var("PCBR_PAIR_BRIDGE").is_ok_and(|s| s == "0");
    let mut fp_pads: Vec<Vec<PadId>> = vec![Vec::new(); chk.board.fps.len()];
    for (i, pd) in chk.board.pads.iter().enumerate() {
        if let Some(v) = fp_pads.get_mut(pd.fp as usize) {
            v.push(i as PadId);
        }
    }
    for (dp, &(p, n)) in pairs.iter().enumerate() {
        // "=<name>": exactly that P net
        let skip = only.as_ref().is_some_and(|s| match s.strip_prefix('=') {
            Some(exact) => chk.board.nets[p as usize].name != exact,
            None => !chk.board.nets[p as usize].name.contains(s.as_str()),
        });
        if skip {
            continue;
        }
        let rules = pair_rules(&chk.board, p);
        if rules.gap_rule.iter().all(|r| r.is_none()) && rules.unc_max.is_none() {
            continue;
        }
        // the human's via count: reported in the measurement mode only (the judge counts it from human.routes)
        let human_vias = if href { nc[p as usize].vias.len() + nc[n as usize].vias.len() } else { 0 };
        let mut st = PairStat { p, n, unc_max: rules.unc_max, skew_max: rules.skew_max, human_vias, class_gap: rules.class_gap_only, ..Default::default() };
        let mut grp_p = pad_groups(&chk.board, &chk.board.net_pads[p as usize]);
        let mut grp_n = pad_groups(&chk.board, &chk.board.net_pads[n as usize]);
        if bridge && grp_p.len() != grp_n.len() {
            bridge_join(&chk.board, &fp_pads, p, n, &mut grp_p, &mut grp_n);
        }
        let gp: Vec<PadId> = grp_p.iter().map(|g| g[0]).collect();
        let gn: Vec<PadId> = grp_n.iter().map(|g| g[0]).collect();
        let pos = |x: PadId| chk.board.pads[x as usize].pos;
        let plain = |pad: PadId| {
            let pd = &chk.board.pads[pad as usize];
            EscCand { term: Term { pt: pd.pos, layers: pd.layers & sigl, pad: Some(pad), arr: None, dir: None }, ts: Vec::new(), vs: Vec::new(), depth: 0 }
        };
        let routable: LayerSet = (0..chk.board.layers.len() as LayerId)
            .filter(|&l| sigl & layer_bit(l) != 0 && chk.board.default_profile(p, l).is_some() && chk.board.default_profile(n, l).is_some())
            .fold(0, |m, l| m | layer_bit(l));
        let (mut esc_t, mut esc_v) = (Vec::new(), Vec::new());
        let mut terms: Vec<(Term, Term)> = Vec::new();
        let mut fail: Option<String> = None;
        // one pad node per net (H43: 15 connector-only pairs, H39: 2): nothing to connect; status "nothing", left
        // out of the pair counts (PCBR_HUMAN_REF=1: also no human copper on either net, as before)
        let bare = |x: NetId| !href || (nc[x as usize].tracks.is_empty() && nc[x as usize].vias.is_empty());
        if gp.len() <= 1 && gn.len() <= 1 && bare(p) && bare(n) {
            st.status = "nothing".into();
            stats.push(st);
            continue;
        }
        if gp.len() != gn.len() || gp.len() < 2 || gp.len() > 6 {
            fail = Some(format!("topology:{}:{}", gp.len(), gn.len()));
        }
        let k = gp.len();
        // each P node with an N node (greedy by distance), then the P nodes in the shortest open path
        let mut cand: Vec<(f64, usize, usize)> = (0..k).flat_map(|i| (0..gn.len()).map(move |j| (i, j))).map(|(i, j)| (dlen(pos(gp[i]), pos(gn[j])), i, j)).collect();
        cand.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let mut mate = vec![usize::MAX; k];
        let mut used = vec![false; gn.len()];
        for &(_, i, j) in &cand {
            if mate[i] == usize::MAX && !used[j] {
                mate[i] = j;
                used[j] = true;
            }
        }
        let order = if fail.is_none() { shortest_path_order(&gp.iter().map(|&x| pos(x)).collect::<Vec<_>>()) } else { Vec::new() };
        for (oi, &e) in order.iter().enumerate() {
            let (pad_p, pad_n) = (gp[e], gn[mate[e]]);
            let ap = arrays.get(&chk.board.pads[pad_p as usize].fp);
            let an = arrays.get(&chk.board.pads[pad_n as usize].fp);
            if (ap.is_none() && an.is_none()) || ball {
                let (mut a, mut c) = (plain(pad_p).term, plain(pad_n).term);
                // PE1: an array ball knows its array
                if let Some(pe) = &pe {
                    a.arr = pe.by_fp.get(&chk.board.pads[pad_p as usize].fp).map(|&i| i as u32);
                    c.arr = pe.by_fp.get(&chk.board.pads[pad_n as usize].fp).map(|&i| i as u32);
                }
                terms.push((a, c));
                continue;
            }
            if oi != 0 && oi + 1 != order.len() {
                fail = Some("topology:array-inner".into());
                break;
            }
            let cp = match ap {
                Some(bb) => escape_walk(&chk.board, human, &nc[p as usize], pad_p, bb),
                None => vec![plain(pad_p)],
            };
            let cn = match an {
                Some(bb) => escape_walk(&chk.board, human, &nc[n as usize], pad_n, bb),
                None => vec![plain(pad_n)],
            };
            match pick_escapes(&cp, &cn, routable, ap.or(an)) {
                Some((a, c)) => {
                    esc_t.extend(a.ts.iter().chain(c.ts.iter()).copied());
                    esc_v.extend(a.vs.iter().chain(c.vs.iter()).copied());
                    terms.push((a.term, c.term));
                }
                None => {
                    if std::env::var("PCBR_PAIR_DEBUG").is_ok_and(|s| chk.board.nets[p as usize].name.contains(s.as_str())) {
                        eprintln!(
                            "no-escape: {} pads {} / {}: candidates {} / {}, human tracks {} / {}",
                            chk.board.nets[p as usize].name,
                            chk.board.pads[pad_p as usize].num,
                            chk.board.pads[pad_n as usize].num,
                            cp.len(),
                            cn.len(),
                            nc[p as usize].tracks.len(),
                            nc[n as usize].tracks.len()
                        );
                    }
                    fail = Some("no-escape".into());
                    break;
                }
            }
        }
        // no coupled set-up: two single-net chains, each array ball from its own first escape exit (or its pad)
        let mut chains: [Vec<Term>; 2] = [Vec::new(), Vec::new()];
        if fail.is_some() {
            esc_t.clear();
            esc_v.clear();
            terms.clear();
            for (ci, (net, g)) in [(p, &gp), (n, &gn)].into_iter().enumerate() {
                let mut ts: Vec<Term> = Vec::new();
                for &pad in g.iter() {
                    let e = match arrays.get(&chk.board.pads[pad as usize].fp) {
                        Some(bb) if !ball => pick_escape_one(&escape_walk(&chk.board, human, &nc[net as usize], pad, bb), routable, bb).unwrap_or_else(|| plain(pad)),
                        _ => plain(pad),
                    };
                    esc_t.extend(e.ts.iter().copied());
                    esc_v.extend(e.vs.iter().copied());
                    ts.push(e.term);
                }
                let ord = chain_order(&ts.iter().map(|t| t.pt).collect::<Vec<_>>());
                chains[ci] = ord.into_iter().map(|i| ts[i].clone()).collect();
            }
            if chains.iter().all(|c| c.len() < 2) {
                st.status = fail.unwrap();
                stats.push(st);
                continue;
            }
        }
        let gh = if !href {
            vec![None; chk.board.layers.len()]
        } else if geo_rec {
            pairgeo_gaps(&chk.board, dp)
        } else {
            human_gaps(chk, human, p, n, &rules)
        };
        if geo_rec && geo_check {
            // PCBR_PAIR_GEO_CHECK=1: the PAIRGEO gaps against this exe's own measurement inside the rule window
            let gm = human_gaps(chk, human, p, n, &rules);
            for l in 0..gh.len() {
                if gh[l] != gm[l] {
                    eprintln!("GEOCHK {} layer {} pairgeo {:?} measured {:?} window {:?}", chk.board.nets[p as usize].name, l, gh[l], gm[l], rules.gap[l]);
                }
            }
        }
        if geo_check {
            // check only: no routing
            continue;
        }
        let any_h = gh.iter().flatten().copied().next();
        let mut geo = vec![None; chk.board.layers.len()];
        let mut geo_h = vec![None; chk.board.layers.len()];
        for &l in &chk.board.signal_layers() {
            let (Some(pid_p), Some(pid_n)) = (chk.board.default_profile(p, l), chk.board.default_profile(n, l)) else { continue };
            let (lo, opt, hi) = rules.gap[l as usize];
            let mk = |pid_p: ProfId, pid_n: ProfId, gap: i64| {
                let (wp, wn) = (chk.board.profiles[pid_p as usize].width, chk.board.profiles[pid_n as usize].width);
                // inside the window with 2 µm to spare (diagonal offsets round outward by up to 2 nm)
                let mut gap = gap;
                if let Some(m) = lo {
                    gap = gap.max(m + 2_000);
                }
                if let Some(m) = hi {
                    gap = gap.min(m - 2_000);
                }
                let s = gap + (wp + wn) / 2;
                let hp = s / 2;
                Geo { pid_p, pid_n, wp, wn, gap, hp, hn: s - hp, gmin: lo, gmax: hi }
            };
            let dflt = lo.unwrap_or(150_000).max(100_000);
            let human_gap = gh[l as usize].or(any_h);
            // A15: the net-class width and gap first (PCBR_PAIR_GAP=human: the human's gap with the net-class width, v2;
            // without PCBR_HUMAN_REF=1 there is no human gap)
            let pref_gap = if gap_human_first { human_gap.or(opt) } else { opt.or(human_gap) }.unwrap_or(dflt);
            geo[l as usize] = Some(mk(pid_p, pid_n, pref_gap));
            if !hw.is_empty() {
                let (hp, hn) = (hw.get(&(p, l)).copied().unwrap_or(pid_p), hw.get(&(n, l)).copied().unwrap_or(pid_n));
                let gap_h = if href {
                    human_gap.or(opt).unwrap_or(dflt)
                } else {
                    // G1: the gap is necked only down to a DRU minimum below opt (the approved rule, coordinator 11-15):
                    // the window's minimum + 2 µm (mk) when it is below opt, else opt; then at least the P-N clearance.
                    // PCBR_PAIR_G1GAP=old: the minimum + 2 µm or the clearance, as before (an opt-only rule then
                    // necked the gap to the clearance)
                    let (cp, cn) = (chk.board.nets[p as usize].cls, chk.board.nets[n as usize].cls);
                    let pf = &chk.board.profiles;
                    let clr = pf[hp as usize].clr.max(pf[hn as usize].clr).max(chk.board.pair_clearance(cp, cn, l));
                    let floor = match (lo, opt) {
                        (Some(m), Some(o)) if m < o => 0,
                        (_, Some(o)) if !g1gap_old => o,
                        _ => 0,
                    };
                    let lo2 = lo.map_or(0, |m| m + 2_000);
                    if g1gap_list && clr.max(floor).max(lo2) != clr.max(lo2) {
                        eprintln!("g1gap: {} L{}: gap {} -> {} (window {:?} / {:?} / {:?})", chk.board.nets[p as usize].name, l, clr.max(lo2), clr.max(floor).max(lo2), lo, opt, hi);
                    }
                    clr.max(floor)
                };
                geo_h[l as usize] = Some(mk(hp, hn, gap_h));
            }
        }
        let same = |a: &Option<Geo>, b: &Option<Geo>| match (a, b) {
            (Some(x), Some(y)) => x.pid_p == y.pid_p && x.pid_n == y.pid_n && x.gap == y.gap,
            (None, None) => true,
            _ => false,
        };
        let geo_h = if !hw.is_empty() && geo.iter().zip(geo_h.iter()).any(|(a, b)| !same(a, b)) { Some(geo_h) } else { None };
        esc_t.sort_unstable();
        esc_t.dedup();
        esc_v.sort_unstable();
        esc_v.dedup();
        let segs: Vec<[(Term, Term); 2]> = terms.windows(2).map(|w| [w[0].clone(), w[1].clone()]).collect();
        // (b): every pad of a merged terminal node other than its first
        let mut extra: Vec<(bool, PadId, PadId)> = Vec::new();
        for (is_p, groups) in [(true, &grp_p), (false, &grp_n)] {
            for g in groups.iter() {
                extra.extend(g[1..].iter().map(|&x| (is_p, x, g[0])));
            }
        }
        jobs.push(PairJob { p, n, segs, geo, geo_h, rules, esc_t, esc_v, human_vias, chains, single: fail, extra });
    }
    // fixed escapes of every pair first
    let mut esc = Routes::new(chk.board.hash, "pair");
    let mut all_t: Vec<usize> = jobs.iter().flat_map(|j| j.esc_t.iter().copied()).collect();
    let mut all_v: Vec<usize> = jobs.iter().flat_map(|j| j.esc_v.iter().copied()).collect();
    all_t.sort_unstable();
    all_t.dedup();
    all_v.sort_unstable();
    all_v.dedup();
    let fixed = |f: &str| if f.contains('F') { f.to_string() } else { format!("F{}", f.trim_start_matches('-')) };
    for &ti in &all_t {
        let mut t = human.tracks[ti].clone();
        t.flags = fixed(&t.flags);
        esc.tracks.push(t);
    }
    for (k, &vi) in all_v.iter().enumerate() {
        let mut v = human.vias[vi].clone();
        v.flags = fixed(&v.flags);
        esc.vias.push(v);
        if let Some(&(_, m)) = human.vflash.iter().find(|(i, _)| *i == vi) {
            esc.vflash.push((k, m));
        }
    }
    let (eids, _) = chk.load_routes(&esc);
    let esc_ids: HashMap<usize, ItemId> = all_t.iter().copied().zip(eids.iter().copied()).collect();
    let jl = |j: &PairJob| j.segs.iter().map(|s| dlen(s[0].0.pt, s[1].0.pt)).sum::<f64>();
    jobs.sort_by(|a, b| jl(a).partial_cmp(&jl(b)).unwrap());
    // PE1, M9: pairs with array ends first, deepest end (ring depth of the shallower ball) first; the rest as before
    if let Some(pe) = &pe {
        let dep = |j: &PairJob| {
            j.segs
                .iter()
                .flat_map(|s| s.iter())
                .filter_map(|t| {
                    let a = &pe.arrs[t.0.arr.or(t.1.arr)? as usize];
                    Some(a.depth(t.0.pt).min(a.depth(t.1.pt)))
                })
                .max()
        };
        jobs.sort_by_key(|j| match dep(j) {
            Some(d) => (0, -d),
            None => (1, 0),
        });
    }
    let mut out = esc;
    if let Some(pr) = pre {
        out.lopen = pr.lopen.iter().filter(|x| x.1.is_none()).cloned().collect();
    }
    let mut rt = PairRouter::new(chk);
    rt.pe = pe;
    if rt.log {
        eprintln!("pair: {} jobs, lattice pitch {}", jobs.len(), rt.pitch());
    }
    // two passes (PCBR_PAIR_POPS1 > 0): every pair first with the low pop limit and no single-net A*, then the
    // failed ones with the full limit (coupled search again only where the limit was hit) and the A* fallbacks
    let pops2 = rt.max_pops;
    let pops1 = std::env::var("PCBR_PAIR_POPS1").ok().and_then(|s| s.parse::<usize>().ok()).unwrap_or(150_000).min(pops2);
    let two = pops1 > 0 && pops1 < pops2;
    let mut res: Vec<Option<PairStat>> = vec![None; jobs.len()];
    // each pair's emitted copper, and the order of emission (the order of the output's records)
    let mut ems: Vec<Option<Emitted>> = (0..jobs.len()).map(|_| None).collect();
    let mut order: Vec<usize> = Vec::new();
    let mut retry: Vec<usize> = Vec::new();
    for pass in 0..if two { 2 } else { 1 } {
        let tpass = Instant::now();
        let idx: Vec<usize> = if pass == 0 { (0..jobs.len()).collect() } else { std::mem::take(&mut retry) };
        for ji in idx {
            let job = &jobs[ji];
            if time_limit_s > 0.0 && t0.elapsed().as_secs_f64() > time_limit_s {
                if res[ji].is_none() {
                    res[ji] = Some(PairStat { p: job.p, n: job.n, unc_max: job.rules.unc_max, skew_max: job.rules.skew_max, human_vias: job.human_vias, hesc: job.esc_t.len() + job.esc_v.len(), class_gap: job.rules.class_gap_only, status: "time".into(), ..Default::default() });
                }
                continue;
            }
            if two && pass == 0 && job.single.is_some() {
                retry.push(ji);
                continue;
            }
            let prev = res[ji].take();
            let pops_hit = prev.as_ref().map_or(true, |s| s.status.contains("pops"));
            rt.max_pops = if !two { pops2 } else if pass == 0 { pops1 } else if pops_hit { pops2 } else { 1 };
            rt.allow_astar = !two || pass == 1;
            rt.dbg = rt.dbg_pat.as_ref().is_some_and(|s| rt.chk.board.nets[job.p as usize].name.contains(s.as_str()));
            if rt.dbg {
                eprintln!("pair {} {} pass {}: {} segs, geo {:?}", job.p, rt.chk.board.nets[job.p as usize].name, pass, job.segs.len(), job.geo.iter().enumerate().filter_map(|(l, g)| g.map(|g| (l, g.gap, g.wp, g.hp, g.hn))).collect::<Vec<_>>());
            }
            rt.dgb_defer = two && pass == 0;
            rt.dgb_allowed = true;
            let (mut st, mut em) = rt.route(job, human, &esc_ids);
            st.vtry = rt.sdiag[0];
            st.vok = rt.sdiag[1];
            st.capped = rt.sdiag[2];
            st.p2 = rt.p2_diag;
            // weighted search (hw > 1) not clean: the exact search once more, the better result kept (clean, then
            // coupled, then routed at all); in the first pass only for routed pairs (the failed ones come back).
            // M1: a weighted result made with a dogbone gets the exact search too, without dogbones, and that one is
            // kept when it couples (as with the switch off); a coupled weighted result's exact search has none either.
            let dgb_w = st.dgb_ok > 0;
            if rt.hw > 1.0 && rt.hw_retry && (!st.clean || dgb_w) && job.single.is_none() && (st.routed || !two || pass == 1 || dgb_w) && rt.max_pops > 1 {
                let rank = |s: &PairStat| if s.clean { 3 } else if s.routed && s.astar == 0 && s.fallbacks == 0 { 2 } else if s.routed { 1 } else { 0 };
                if let Some(e) = &em {
                    rt.unemit(e);
                }
                let hw0 = rt.hw;
                rt.hw = 1.0;
                rt.dgb_allowed = rank(&st) < 2 && !dgb_w;
                let tr = Instant::now();
                let (mut st2, em2) = rt.route(job, human, &esc_ids);
                rt.prof.retry_s += tr.elapsed().as_secs_f64();
                rt.dgb_allowed = true;
                rt.hw = hw0;
                st2.p2 = rt.p2_diag;
                st2.vtry = st.vtry + rt.sdiag[0];
                st2.vok = st.vok + rt.sdiag[1];
                st2.capped = st.capped + rt.sdiag[2];
                st2.pops += st.pops;
                st2.seconds += st.seconds;
                if rank(&st2) > rank(&st) || (dgb_w && rank(&st2) >= 2) {
                    st2.hw1 = true;
                    st = st2;
                    em = em2;
                } else {
                    if let Some(e) = &em2 {
                        rt.unemit(e);
                    }
                    em = em.map(|e| rt.reemit(&e));
                    (st.vtry, st.vok, st.capped, st.pops, st.seconds) = (st2.vtry, st2.vok, st2.capped, st2.pops, st2.seconds);
                }
            }
            // P2: a routed pair left dirty by out-of-window couplings is searched once more with those pieces blocked
            // on every connection, and kept only when it comes out clean
            if rt.p2 && rt.p2_gap && st.routed && !st.clean && st.gap_bad > 0 && job.single.is_none() && rt.max_pops > 1 {
                let pieces = em.as_ref().map(|e| rt.gap_pieces(job, e, human, &esc_ids)).unwrap_or_default();
                if !pieces.is_empty() {
                    if let Some(e) = &em {
                        rt.unemit(e);
                    }
                    rt.gap_block = pieces;
                    let tr = Instant::now();
                    let (mut st3, em3) = rt.route(job, human, &esc_ids);
                    rt.prof.retry_s += tr.elapsed().as_secs_f64();
                    rt.gap_block.clear();
                    st3.p2 = rt.p2_diag;
                    st3.vtry = st.vtry + rt.sdiag[0];
                    st3.vok = st.vok + rt.sdiag[1];
                    st3.capped = st.capped + rt.sdiag[2];
                    st3.pops += st.pops;
                    st3.seconds += st.seconds;
                    st3.hw1 = st.hw1;
                    if st3.clean {
                        st3.p2_gap = 2;
                        st = st3;
                        em = em3;
                    } else {
                        if let Some(e) = &em3 {
                            rt.unemit(e);
                        }
                        em = em.map(|e| rt.reemit(&e));
                        st.p2_gap = 1;
                        (st.vtry, st.vok, st.capped, st.pops, st.seconds) = (st3.vtry, st3.vok, st3.capped, st3.pops, st3.seconds);
                        // LYR: the retry's failed escapes count too
                        st.lyr = match (st.lyr, st3.lyr) {
                            (Some(a), Some(b)) => Some(a.min(b)),
                            (a, b) => a.or(b),
                        };
                    }
                }
            }
            if let Some(pv) = &prev {
                st.pops += pv.pops;
                st.seconds += pv.seconds;
                st.vtry += pv.vtry;
                st.vok += pv.vok;
                st.capped += pv.capped;
                if !pops_hit {
                    // the coupled search was not repeated (pop cap 1): the first pass's reason stands
                    st.cfail = pv.cfail.clone();
                }
                // LYR: the fewest free layers over both passes' failed escapes (the first pass's esc: reason can stand)
                st.lyr = match (st.lyr, pv.lyr) {
                    (Some(a), Some(b)) => Some(a.min(b)),
                    (a, b) => a.or(b),
                };
                if !st.routed && !pops_hit {
                    // the coupled search was not repeated: keep the first pass's reason
                    st.status = format!("{}+{}", pv.status, if job.single.is_some() { "single" } else { "astar" });
                }
            }
            if rt.log {
                eprintln!(
                    "pair {} {} {} unc {}/{:?} skew {}/{:?} vias {}/{} bumps {} pops {} {:.2}s",
                    job.p, encode_str(&rt.chk.board.nets[job.p as usize].name), st.status, st.unc, st.unc_max, st.skew, st.skew_max, st.vias, st.human_vias, st.bumps, st.pops, st.seconds
                );
            }
            if let Some(em) = em {
                // PE1: the pair's copper closes via sites of the other balls
                if rt.pe.is_some() {
                    rt.site_keep(&em, job.p, job.n);
                }
                order.push(ji);
                ems[ji] = Some(em);
            } else if two && pass == 0 {
                retry.push(ji);
            }
            res[ji] = Some(st);
        }
        rt.prof.pass_s[pass] += tpass.elapsed().as_secs_f64();
    }
    // M5 skew closure post-pass (PCBR_PAIR_CLOSE=post; design\TUNE_ROOM_DECISION.md §1): after every pair is laid
    if close::on() {
        close::post_pass(&mut rt, &jobs, &mut res, &mut ems, human, &esc_ids, &arrays, t0, time_limit_s);
    }
    for &ji in &order {
        if let Some(em) = &ems[ji] {
            out.tracks.extend(em.tracks.iter().cloned());
            out.vias.extend(em.vias.iter().cloned());
        }
    }
    // a group skew rule (no within_diff_pairs) is judged on the final copper: a routed pair with a net outside it
    // is not clean
    let gbad = group_skew_bad(&rt.chk.board, &out);
    for mut st in res.into_iter().flatten() {
        if !st.routed {
            out.open.push((st.p, st.status.clone()));
            out.open.push((st.n, st.status.clone()));
        } else if gbad.contains(&st.p) || gbad.contains(&st.n) {
            st.status = if st.clean { "dirty:gskew".into() } else { format!("{}:gskew", st.status) };
            st.clean = false;
        }
        stats.push(st);
    }
    // connectivity of both nets in the final output (KiCad's unconnected list is capped and cannot be used here), the
    // vias as the judge's board has them: harness\kexport.apply writes no remove-unused-layers mode, so the VFLASH
    // records of kept escape vias do not reach it (as `pcbr pairopen`)
    let applied = Routes { vflash: Vec::new(), ..out.clone() };
    for s in stats.iter_mut().filter(|s| s.status != "nothing") {
        s.open = length::net_open(&rt.chk.board, &applied, s.p) + length::net_open(&rt.chk.board, &applied, s.n);
    }
    // class-gap pairs (PCBR_PAIR_CLASSGAP=1) are counted apart, outside the pair totals
    let routed = stats.iter().filter(|s| s.routed && !s.class_gap).count();
    let clean = stats.iter().filter(|s| s.clean && !s.class_gap).count();
    let nothing = stats.iter().filter(|s| s.status == "nothing").count();
    let cg = stats.iter().filter(|s| s.class_gap && s.status != "nothing").count();
    out.stat("pairs", stats.len() - nothing - cg);
    out.stat("pairs_nothing", nothing);
    out.stat("pairs_routed", routed);
    out.stat("pairs_clean", clean);
    if cg > 0 {
        out.stat("pairs_class_gap", cg);
        out.stat("pairs_class_gap_clean", stats.iter().filter(|s| s.clean && s.class_gap).count());
    }
    // MODULE TEST label (MERGED.md §5): pairs that start from, and keep, the human's escape copper
    let hesc_pairs = stats.iter().filter(|s| s.hesc > 0).count();
    let module_test = if hesc_pairs > 0 { "human_escapes" } else { "none" };
    out.stat("module_test", module_test);
    out.stat("pairs_human_escapes", hesc_pairs);
    // PE1: array ends of routed pairs, those escaped (E1, E2), the balls the site model serves and those it lost
    let made = |s: &PairStat| s.esc.chars().filter(|&c| c == 'n' || c == 'v' || c == 's').count();
    if let Some(pe) = &rt.pe {
        out.stat("pair_esc_ends", stats.iter().map(|s| s.esc.len()).sum::<usize>());
        out.stat("pair_esc_made", stats.iter().map(made).sum::<usize>());
        out.stat("pair_esc_site_served", pe.served0);
        out.stat("pair_esc_site_lost", pe.lost);
        // M3: S0's VIAMIN records, and the output vias on a VIAMIN padstack (E2 sites inside a BGA region)
        out.stat("pair_esc_viamin_rows", rt.chk.board.via_mins.len());
        let ps: HashSet<(NetId, SpanId, Pt)> = rt.via_pad.keys().copied().collect();
        let nvm = out.vias.iter().filter(|v| ps.contains(&(v.net, v.span, v.p))).count();
        out.stat("pair_esc_viamin_vias", nvm);
        // XSITE: output vias on shifted E2 sites, outside and within the mask web of their own ball
        if rt.xsite > 0 {
            let xs = |t: u8| out.vias.iter().filter(|v| rt.xs_pt.get(&(v.net, v.span, v.p)) == Some(&t)).count();
            let (n1, n2) = (xs(1), xs(2));
            out.stat("pair_esc_xs", n1);
            out.stat("pair_esc_xs_near", n2);
        }
        // SPLIT: E3 candidates tried, by outcome
        if rt.split > 0 {
            out.stat("pair_esc_split_to", if rt.split == 2 { "apron" } else { "exit" });
            out.stat("pair_esc_split_tried", rt.split_tried);
            let mut w: Vec<(&str, usize)> = rt.split_why.iter().map(|(k, v)| (*k, *v)).collect();
            w.sort();
            for (k, v) in w {
                out.stat(&format!("pair_esc_split_{}", k), v);
            }
        }
        // GATE: candidates tried, by outcome
        if rt.gate {
            out.stat("pair_esc_gate_tried", rt.gate_tried);
            let mut w: Vec<(&str, usize)> = rt.gate_why.iter().map(|(k, v)| (*k, *v)).collect();
            w.sort();
            for (k, v) in w {
                out.stat(&format!("pair_esc_gate_{}", k), v);
            }
        }
    }
    // PCBR_PAIR_ESC_LYR=1 (ball mode, count-only, ITEM12_DECISION.md item 6): free layers at the gate of the pair's
    // failed escapes, read as each failed (`PairRouter::gate_free_end`); PAIR `lyr=<fewest free>/<layers>`, `-`
    // when no escape of the pair failed
    let lyr_on = pe1 && rt.lyr_on;
    if lyr_on {
        out.stat("pair_esc_lyr_layers", rt.sig.len());
        out.stat("pair_esc_lyr0_unclean", stats.iter().filter(|s| !s.clean && s.lyr == Some(0)).count());
    }
    out.stat("seconds", format!("{:.3}", t0.elapsed().as_secs_f64()));
    // XSITE: per pair, its output vias on shifted E2 sites (`xs=`, `xs_near=`)
    let xs_of = |s: &PairStat, t: u8| out.vias.iter().filter(|v| (v.net == s.p || v.net == s.n) && rt.xs_pt.get(&(v.net, v.span, v.p)) == Some(&t)).count();
    // SPLIT: the array reference of each escape letter
    let esc_refs = |s: &PairStat| -> String {
        let Some(pe) = &rt.pe else { return String::new() };
        s.esc_arr.iter().map(|&a| encode_str(&rt.chk.board.fps[pe.arrs[a as usize].fp as usize].reference)).collect::<Vec<_>>().join(",")
    };
    let dash = |v: Option<i64>| v.map_or("-".to_string(), |x| x.to_string());
    let vp = *rt.vprof.borrow();
    let mut text = rt.prof.line();
    text.push_str(&rt.prof.wall_line());
    text.push_str(&format!("PROFVIA rule_s={:.1} via_legal_s={:.1} legs_s={:.1} legs_reached={}\n", vp[0], vp[1], vp[2], vp[3] as u64));
    text.push_str(&format!("STAT module_test={} pairs_human_escapes={}\n", module_test, hesc_pairs));
    for s in &stats {
        let bd = &rt.chk.board;
        text.push_str(&format!(
            "PAIR {} {} {} {} routed={} status={} unc={} unc_max={} skew={} skew_max={} gap_bad={} vias={} human_vias={} bumps={} fallbacks={} astar={} len={} pops={} seconds={:.2} cfail={} vtry={} vok={} capped={} hgeo={} hw1={} acc={} hesc={} dgb={}/{}/{} stub={}/{}/{} p2={}/{}/{}/{} vt={}/{}/{} open={} tunerej={}/{}/{}/{} close={}/{}/{}/{}/{} closeruns={}{}\n",
            s.p,
            s.n,
            encode_str(&bd.nets[s.p as usize].name),
            encode_str(&bd.nets[s.n as usize].name),
            s.routed as u8,
            s.status,
            s.unc,
            dash(s.unc_max),
            s.skew,
            dash(s.skew_max),
            s.gap_bad,
            s.vias,
            s.human_vias,
            s.bumps,
            s.fallbacks,
            s.astar,
            s.len,
            s.pops,
            s.seconds,
            if s.cfail.is_empty() { "-" } else { s.cfail.as_str() },
            s.vtry,
            s.vok,
            s.capped,
            s.hgeo as u8,
            s.hw1 as u8,
            s.acc,
            s.hesc,
            s.dgb_ok,
            s.dgb_found,
            s.dgb_tried,
            s.stub_ok,
            s.stub_need,
            s.stub_gap,
            s.p2[0],
            s.p2[1],
            s.p2[2],
            s.p2_gap,
            s.vt_ok,
            s.vt_sites,
            s.vt_tried,
            s.open,
            s.tunerej[0],
            s.tunerej[1],
            s.tunerej[2],
            s.tunerej[3],
            s.close[0],
            s.close[1],
            s.close[2],
            s.close[3],
            if s.close_why.is_empty() { "-" } else { s.close_why },
            s.close_runs.map_or("-".to_string(), |r| r.to_string()),
            // fields only some modes have: cg (PCBR_PAIR_CLASSGAP=1), esc (PE1, ball mode), xs (XSITE), lyr (LYR),
            // esc_at (SPLIT: the array reference of each `esc` letter)
            format!(
                "{}{}{}{}{}",
                if s.class_gap { " cg=1" } else { "" },
                if pe1 { format!(" esc={}/{}/{}", made(s), s.esc.len(), if s.esc.is_empty() { "-" } else { s.esc.as_str() }) } else { String::new() },
                if pe1 && rt.xsite > 0 { format!(" xs={} xs_near={}", xs_of(s, 1), xs_of(s, 2)) } else { String::new() },
                if lyr_on { format!(" lyr={}/{}", s.lyr.map_or("-".to_string(), |f| f.to_string()), rt.sig.len()) } else { String::new() },
                if pe1 && (rt.split > 0 || rt.gate) && !s.esc_arr.is_empty() { format!(" esc_at={}", esc_refs(s)) } else { String::new() }
            )
        ));
    }
    (out, stats, text)
}
