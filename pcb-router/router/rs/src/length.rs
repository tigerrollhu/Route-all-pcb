//! KiCad length engine (relation 10, ARCH §1.2). Owner: B (M0b).
//! Net length = KiCad 9 `DRC_TEST_PROVIDER_MATCHED_LENGTH` total: track and arc lengths (`GetLength()`), human arcs
//! taken from routes `ARC` records (FORMAT.md Change 2026-11-14b item 15); vias add KiCad's stack-up distance between
//! their outermost connected layers when the board uses heights (item 16, `kicad_via_lengths`).
//! Diff pairs = KiCad 9 `DRC_TEST_PROVIDER_DIFF_PAIR_COUPLING` (straight segments): exactly parallel P/N segments,
//! common parallel projection, integer gap, obstacle test between the nearest points, uncoupled =
//! max(len P, len N) - coupled N length of the segments whose gap passes. Lengths never decide legality.
use crate::board::{Board, LayerId, NetId};
use crate::check::Checker;
use crate::geom::{shape_ge, shapes_touch, BBox, Pt, Shape};
use crate::index::RoutedGeom;
use crate::routes::Routes;

/// Euclidean length of a segment in nm.
pub fn seg_len(a: Pt, b: Pt) -> f64 {
    let dx = (b.x - a.x) as f64;
    let dy = (b.y - a.y) as f64;
    (dx * dx + dy * dy).sqrt()
}

/// Total routed length per net (index = net id), arcs as their chords.
pub fn net_lengths(routes: &Routes, nnets: usize) -> Vec<f64> {
    let mut v = vec![0.0; nnets];
    for t in &routes.tracks {
        if (t.net as usize) < nnets {
            v[t.net as usize] += seg_len(t.a, t.b);
        }
    }
    v
}

/// Total wire length of a routes file in nm (the judge's `wl_mm` x 1e6), arcs as their chords.
pub fn total_length(routes: &Routes) -> f64 {
    routes.tracks.iter().map(|t| seg_len(t.a, t.b)).sum()
}

/// Length of one net, arcs as their chords.
pub fn net_length(routes: &Routes, net: NetId) -> f64 {
    routes.tracks.iter().filter(|t| t.net == net).map(|t| seg_len(t.a, t.b)).sum()
}

/// KiCad 9 `CalcArcCenter(VECTOR2D start, mid, end)` (libs/kimath trigo.cpp): slope form with propagated rounding
/// uncertainty, snapped to a multiple of 100 nm or 10 nm when that lies within the uncertainty.
fn kicad_arc_center_f(s: Pt, m: Pt, e: Pt) -> (f64, f64) {
    let (xs, ys, xm, ym, xe, ye) = (s.x as f64, s.y as f64, m.x as f64, m.y as f64, e.x as f64, e.y as f64);
    let y21 = ym - ys;
    let mut x21 = xm - xs;
    let y32 = ye - ym;
    let mut x32 = xe - xm;
    if (x21 == 0.0 && y32 == 0.0) || (y21 == 0.0 && x32 == 0.0) {
        return ((xs + xe) / 2.0, (ys + ye) / 2.0);
    }
    if x21 == 0.0 {
        x21 = f64::EPSILON;
    }
    if x32 == 0.0 {
        x32 = -f64::EPSILON;
    }
    let mut a = y21 / x21;
    let mut b = y32 / x32;
    let da = a * ((0.5 / y21).powi(2) + (0.5 / x21).powi(2)).sqrt();
    let db = b * ((0.5 / y32).powi(2) + (0.5 / x32).powi(2)).sqrt();
    if a == b {
        if s == e {
            return ((xs + xm) / 2.0, (ys + ym) / 2.0);
        }
        a += f64::EPSILON;
        b -= f64::EPSILON;
    }
    if a == 0.0 {
        a = 1e-10;
    }
    if b == 0.0 {
        b = 1e-10;
    }
    let h = std::f64::consts::FRAC_1_SQRT_2;
    let p = a * b * (ys - ye);
    let dp = p * ((da / a) * (da / a) + (db / b) * (db / b) + (h / (ys - ye)) * (h / (ys - ye))).sqrt();
    let q = b * (xs + xm);
    let dq = q * ((db / b) * (db / b) + (h / (xs + xm)) * (h / (xs + xm))).sqrt();
    let r = a * (xm + xe);
    let dr = r * ((da / a) * (da / a) + (h / (xm + xe)) * (h / (xm + xe))).sqrt();
    let d2 = 2.0 * (b - a);
    let dd2 = 2.0 * (db * db + da * da).sqrt();
    let nx = p + q - r;
    let dnx = (dp * dp + dq * dq + dr * dr).sqrt();
    let cx = (p + q - r) / d2;
    let dcx = cx * ((dnx / nx) * (dnx / nx) + (dd2 / d2) * (dd2 / d2)).sqrt();
    let ny = (xs + xm) / 2.0 - cx;
    let dny = (1.0 / 8.0 + dcx * dcx).sqrt();
    let f = ny / a;
    let df = f * ((dny / ny) * (dny / ny) + (da / a) * (da / a)).sqrt();
    let cy = f + (ys + ym) / 2.0;
    let dcy = (df * df + 1.0 / 8.0).sqrt();
    let r100x = ((cx + 50.0) / 100.0).floor() * 100.0;
    let r100y = ((cy + 50.0) / 100.0).floor() * 100.0;
    let r10x = ((cx + 5.0) / 10.0).floor() * 10.0;
    let r10y = ((cy + 5.0) / 10.0).floor() * 10.0;
    if (r100x - cx).abs() < dcx && (r100y - cy).abs() < dcy {
        (r100x, r100y)
    } else if (r10x - cx).abs() < dcx && (r10y - cy).abs() < dcy {
        (r10x, r10y)
    } else {
        (cx, cy)
    }
}

/// KiCad `CalcArcCenter(VECTOR2I ...)`: the double centre clamped and rounded to integer nm (`PCB_ARC::GetPosition()`).
pub fn arc_center(a: Pt, m: Pt, b: Pt) -> Option<Pt> {
    let (x, y) = kicad_arc_center_f(a, m, b);
    if !x.is_finite() || !y.is_finite() {
        return None;
    }
    let lo = i32::MIN as f64 + 100.0;
    let hi = i32::MAX as f64 - 100.0;
    Some(Pt::new(x.clamp(lo, hi).round() as i64, y.clamp(lo, hi).round() as i64))
}

fn norm180(mut a: f64) -> f64 {
    while a <= -180.0 {
        a += 360.0;
    }
    while a > 180.0 {
        a -= 360.0;
    }
    a
}

/// KiCad `PCB_ARC::GetLength()`: radius (integer centre to start) times |angle| (start->mid + mid->end, each in (-180, 180]).
pub fn arc_len(a: Pt, m: Pt, b: Pt) -> f64 {
    let Some(c) = arc_center(a, m, b) else { return seg_len(a, b) };
    let ang = |p: Pt| ((p.y - c.y) as f64).atan2((p.x - c.x) as f64).to_degrees();
    let a1 = norm180(ang(m) - ang(a));
    let a2 = norm180(ang(b) - ang(m));
    seg_len(c, a) * (a1 + a2).abs().to_radians()
}

/// Per track: length KiCad counts for it (chords of one human arc share the arc's length, spread over the chords).
pub fn kicad_track_lengths(routes: &Routes) -> Vec<f64> {
    let mut v: Vec<f64> = routes.tracks.iter().map(|t| seg_len(t.a, t.b)).collect();
    for &(t0, n, m) in &routes.arcs {
        if n == 0 || t0 + n > v.len() {
            continue;
        }
        let a = routes.tracks[t0].a;
        let b = routes.tracks[t0 + n - 1].b;
        let l = arc_len(a, m, b) / n as f64;
        for x in v.iter_mut().skip(t0).take(n) {
            *x = l;
        }
    }
    v
}

/// KiCad DRC net lengths (index = net id): tracks plus true arc lengths (no via term; see `drc_net_lengths`).
pub fn kicad_net_lengths(routes: &Routes, nnets: usize) -> Vec<f64> {
    let tl = kicad_track_lengths(routes);
    let mut v = vec![0.0; nnets];
    for (t, l) in routes.tracks.iter().zip(tl) {
        if (t.net as usize) < nnets {
            v[t.net as usize] += l;
        }
    }
    v
}

/// KiCad layer distance between our copper layers `i`, `j` (`RULE len_d_<i>_<j>`, FORMAT.md Change 2026-11-14b item 16).
fn layer_distance(b: &Board, i: LayerId, j: LayerId) -> i64 {
    if i == j {
        return 0;
    }
    let (lo, hi) = if i < j { (i, j) } else { (j, i) };
    let key = format!("len_d_{}_{}", lo, hi);
    b.rules.all.iter().find(|(k, _)| *k == key).map(|(_, v)| *v).unwrap_or(0)
}

/// Per via: the length KiCad 9.0's matched-length DRC adds for it (`RULE len_use_height 1`), emulated exactly:
/// `PCB_VIA::GetOutermostConnectedLayers` loops `layer = TopLayer() ..= BottomLayer()` over raw layer *ids*
/// (F.Cu 0, F.Mask 1, B.Cu 2, ..., In1 4, In2 6, ...), and `CONNECTIVITY_DATA::IsConnectedOnLayer(via, id,
/// {track, arc, via, pad})` holds iff some item connected to the via (anywhere: an anchor of one inside the other's
/// copper on a common layer) has a CN layer range [start, end] holding id (B.Cu counted as INT_MAX). Zone layer
/// overrides do not reach F.Cu / B.Cu of the human vias (`keep_end_layers`). Length = `GetLayerDistance(top, bottom)`
/// (`RULE len_d_*`); a non-copper bottom id sums to the end of the stack (`RULE len_tail_<i>`), a non-copper top gives 0.
/// So a through via counts the whole F.Cu–B.Cu distance iff it is connected to items covering both outer layers
/// (a track on each, a through-hole pad, another through via, ...), else 0 (WREN: 1300 / 1304 nets within 1 µm).
pub fn kicad_via_lengths(b: &Board, routes: &Routes) -> Vec<f64> {
    let mut out = vec![0.0; routes.vias.len()];
    let use_h = b.rules.all.iter().any(|(k, v)| k == "len_use_height" && *v != 0);
    if !use_h || b.layers.is_empty() {
        return out;
    }
    const BCU: i64 = 2;
    let eff = |l: LayerId| -> i64 {
        let k = b.layers[l as usize].kicad_id as i64;
        if k == BCU {
            i64::MAX
        } else {
            k
        }
    };
    let nn = b.nets.len();
    let mut tr_by_net: Vec<Vec<usize>> = vec![Vec::new(); nn];
    for (i, t) in routes.tracks.iter().enumerate() {
        if (t.net as usize) < nn {
            tr_by_net[t.net as usize].push(i);
        }
    }
    let mut vi_by_net: Vec<Vec<usize>> = vec![Vec::new(); nn];
    for (i, v) in routes.vias.iter().enumerate() {
        if (v.net as usize) < nn {
            vi_by_net[v.net as usize].push(i);
        }
    }
    let mut pad_by_net: Vec<Vec<usize>> = vec![Vec::new(); nn];
    for (i, p) in b.pads.iter().enumerate() {
        if (p.net as usize) < nn && p.net != 0 {
            pad_by_net[p.net as usize].push(i);
        }
    }
    let rule = |key: String| b.rules.all.iter().find(|(k, _)| *k == key).map(|(_, v)| *v);
    let cu_of_id = |id: i64| -> Option<LayerId> { (0..b.layers.len()).find(|&l| b.layers[l].kicad_id as i64 == id).map(|l| l as LayerId) };
    let mut flash: Vec<Option<u64>> = vec![None; routes.vias.len()];
    for &(vi, m) in &routes.vflash {
        if vi < flash.len() {
            flash[vi] = Some(m);
        }
    }
    // KiCad SHAPE::Collide with clearance 0 is strict: touching shapes do not collide (WREN: pad via pairs 0.6 mm
    // apart with 0.6 mm discs stay unconnected)
    let collide = |a: &Shape, c: &Shape| !shape_ge(a, c, 0);
    // CN_VISITOR: two non-zone items connect iff their effective shapes collide on a common layer; a via is a disc
    // of its diameter where it is flashed and of its drill elsewhere (routes VFLASH)
    let vshape = |wi: usize, l: LayerId| -> Option<Shape> {
        let w = &routes.vias[wi];
        let ws = &b.spans[w.span as usize];
        if l < ws.top || l > ws.bot {
            return None;
        }
        Some(Shape::Circle { c: w.p, r: cn_via_radius(b, routes, &flash, wi, l) })
    };
    for (vi, v) in routes.vias.iter().enumerate() {
        if v.net as usize >= nn {
            continue;
        }
        let sp = &b.spans[v.span as usize];
        // CN layer ranges [start, end] (effective ids) of the items connected to the via
        let mut ranges: Vec<(i64, i64)> = Vec::new();
        for &ti in &tr_by_net[v.net as usize] {
            let t = &routes.tracks[ti];
            let Some(vs) = vshape(vi, t.layer) else { continue };
            if collide(&vs, &Shape::Capsule { a: t.a, b: t.b, r: t.width / 2 }) {
                ranges.push((eff(t.layer), eff(t.layer)));
            }
        }
        for &pi in &pad_by_net[v.net as usize] {
            let pad = &b.pads[pi];
            // the pad's CN item: its connection layers only (an SMD pad on "*.Cu" is on the first)
            let cl = pad.conn_layers();
            let hit = pad.cu.iter().any(|&sid| {
                let s = &b.statics[sid as usize];
                (sp.top..=sp.bot).any(|l| s.layers & cl & crate::board::layer_bit(l) != 0 && vshape(vi, l).is_some_and(|vs| collide(&vs, &s.shape)))
            });
            if hit && cl != 0 {
                let lo = cl.trailing_zeros() as LayerId;
                let hi = (63 - cl.leading_zeros()) as LayerId;
                ranges.push((eff(lo), eff(hi)));
            }
        }
        for &wi in &vi_by_net[v.net as usize] {
            if wi == vi {
                continue;
            }
            let ws = &b.spans[routes.vias[wi].span as usize];
            let hit = (sp.top.max(ws.top)..=sp.bot.min(ws.bot)).any(|l| match (vshape(vi, l), vshape(wi, l)) {
                (Some(a), Some(c)) => collide(&a, &c),
                _ => false,
            });
            if hit {
                ranges.push((eff(ws.top), eff(ws.bot)));
            }
        }
        if ranges.is_empty() {
            continue;
        }
        let (kt, kb) = (b.layers[sp.top as usize].kicad_id as i64, b.layers[sp.bot as usize].kicad_id as i64);
        let mut top: Option<i64> = None;
        let mut bot: Option<i64> = None;
        for id in kt..=kb {
            let ly = if id == BCU { i64::MAX } else { id };
            if ranges.iter().any(|&(s, e)| s <= ly && ly <= e) {
                if top.is_none() {
                    top = Some(id);
                }
                bot = Some(id);
            }
        }
        let (Some(a), Some(z)) = (top, bot) else { continue };
        if a == z {
            continue;
        }
        let d = match (cu_of_id(a), cu_of_id(z)) {
            (Some(la), Some(lz)) => layer_distance(b, la, lz),
            // GetLayerDistance swaps when z < a or a is B.Cu: the start layer is then non-copper and the sum stays 0
            (Some(la), None) if !(z < a || a == BCU) => rule(format!("len_tail_{}", la)).unwrap_or(0),
            _ => 0,
        };
        out[vi] = d as f64;
    }
    out
}

/// KiCad 9 DRC net length (`DRC_TEST_PROVIDER_MATCHED_LENGTH` total over the whole net): tracks, true arc lengths,
/// via heights (`kicad_via_lengths`) and the pad-to-die lengths of the net's pads (`DIE`, ARCH A14).
pub fn drc_net_lengths(b: &Board, routes: &Routes) -> Vec<f64> {
    let mut v = kicad_net_lengths(routes, b.nets.len());
    for (via, l) in routes.vias.iter().zip(kicad_via_lengths(b, routes)) {
        if (via.net as usize) < v.len() {
            v[via.net as usize] += l;
        }
    }
    for p in &b.pads {
        if p.die != 0 && (p.net as usize) < v.len() && p.net != 0 {
            v[p.net as usize] += p.die as f64;
        }
    }
    v
}

// ---------------------------------------------------------------------------- length rules with fromTo

/// One KiCad board item of the from-to graph: a pad, a straight track, an arc (its chords `t0 .. t0+n-1`), a via.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LenItem {
    Pad(usize),
    Track(usize),
    Arc(usize, usize),
    Via(usize),
}

/// Result of one (length rule, net) group, KiCad 9 `DRC_TEST_PROVIDER_MATCHED_LENGTH`.
#[derive(Clone, Debug)]
pub struct RuleLen {
    /// LRULE k (file order) and name
    pub k: usize,
    pub name: String,
    pub net: NetId,
    /// total = tracks + arcs + via heights + pad-to-die of the pads the rule counts, nm
    pub total: f64,
    pub items: usize,
    pub min: Option<i64>,
    pub max: Option<i64>,
    /// KiCad's `checkLengths`: total < min, else total > max (strict, no epsilon)
    pub violation: bool,
}

/// KiCad `WildCompareString(pattern, name, false)`: `*` any run, `?` one character, case-insensitive.
pub fn wild_match(pattern: &str, name: &str) -> bool {
    let p: Vec<char> = pattern.to_lowercase().chars().collect();
    let s: Vec<char> = name.to_lowercase().chars().collect();
    let (mut i, mut j) = (0usize, 0usize);
    let (mut star, mut mark) = (usize::MAX, 0usize);
    while j < s.len() {
        if i < p.len() && (p[i] == '?' || p[i] == s[j]) {
            i += 1;
            j += 1;
        } else if i < p.len() && p[i] == '*' {
            star = i;
            mark = j;
            i += 1;
        } else if star != usize::MAX {
            i = star + 1;
            mark += 1;
            j = mark;
        } else {
            return false;
        }
    }
    while i < p.len() && p[i] == '*' {
        i += 1;
    }
    i == p.len()
}

/// The CN graph of one net (KiCad `CN_VISITOR`: two items connect iff their effective shapes collide strictly on a
/// common layer; vias are discs of their diameter where flashed, of their drill elsewhere).
struct NetGraph {
    items: Vec<LenItem>,
    adj: Vec<Vec<usize>>,
}

fn item_shapes(b: &Board, routes: &Routes, flash: &[Option<u64>], it: LenItem) -> Vec<(LayerId, Shape)> {
    let cap = |ti: usize| {
        let t = &routes.tracks[ti];
        (t.layer, Shape::Capsule { a: t.a, b: t.b, r: t.width / 2 })
    };
    match it {
        LenItem::Track(ti) => vec![cap(ti)],
        LenItem::Arc(t0, n) => (t0..t0 + n).map(cap).collect(),
        LenItem::Via(vi) => {
            let w = &routes.vias[vi];
            let sp = &b.spans[w.span as usize];
            (sp.top..=sp.bot).map(|l| (l, Shape::Circle { c: w.p, r: cn_via_radius(b, routes, flash, vi, l) })).collect()
        }
        LenItem::Pad(pi) => {
            // a pad's CN item is on its connection layers only (an SMD pad on "*.Cu": the first)
            let cl = b.pads[pi].conn_layers();
            let mut v = Vec::new();
            for &sid in &b.pads[pi].cu {
                let s = &b.statics[sid as usize];
                for l in 0..b.layers.len() as LayerId {
                    if s.layers & cl & crate::board::layer_bit(l) != 0 {
                        v.push((l, s.shape.clone()));
                    }
                }
            }
            v
        }
    }
}

/// Radius of a via's connectivity shape on layer `l` (KiCad 9 `CN_VISITOR`): a via is ALWAYS_FLASHED only on layers
/// where it is not *conditionally* flashed; on the layers its "remove unused layers" mode may strip (`VFLASH` vias:
/// the inner span layers when both end layers are kept, else the whole span) KiCad tests the hole only, even where
/// the via does keep copper (WREN DDR meanders: a track ending 213 µm from a 400 µm via on a kept inner layer is
/// not connected to it; 8 fromTo lengths were 10–461 µm short before).
pub fn cn_via_radius(b: &Board, routes: &Routes, flash: &[Option<u64>], vi: usize, l: LayerId) -> i64 {
    let w = &routes.vias[vi];
    let Some(m) = flash.get(vi).copied().flatten() else { return w.dia / 2 };
    let sp = &b.spans[w.span as usize];
    let keep_ends = m & crate::board::layer_bit(sp.top) != 0 && m & crate::board::layer_bit(sp.bot) != 0;
    let conditional = !keep_ends || (l != sp.top && l != sp.bot);
    if conditional {
        w.drill / 2
    } else {
        w.dia / 2
    }
}

fn net_graph(b: &Board, routes: &Routes, flash: &[Option<u64>], net: NetId, arc_of: &[Option<(usize, usize)>]) -> NetGraph {
    // node order = KiCad's board order: tracks / arcs / vias (routes order), then pads
    let mut items = Vec::new();
    for (ti, t) in routes.tracks.iter().enumerate() {
        if t.net != net {
            continue;
        }
        match arc_of[ti] {
            Some((t0, n)) if t0 == ti => items.push(LenItem::Arc(t0, n)),
            Some(_) => {}
            None => items.push(LenItem::Track(ti)),
        }
    }
    for (vi, v) in routes.vias.iter().enumerate() {
        if v.net == net {
            items.push(LenItem::Via(vi));
        }
    }
    for &pi in &b.net_pads[net as usize] {
        items.push(LenItem::Pad(pi as usize));
    }
    let shapes: Vec<Vec<(LayerId, Shape)>> = items.iter().map(|&it| item_shapes(b, routes, flash, it)).collect();
    let bbs: Vec<BBox> = shapes
        .iter()
        .map(|v| {
            let mut bb = BBox::EMPTY;
            for (_, s) in v {
                bb = bb.union(&s.bbox());
            }
            bb
        })
        .collect();
    let n = items.len();
    let mut adj = vec![Vec::new(); n];
    for i in 0..n {
        for j in i + 1..n {
            if !bbs[i].overlaps(&bbs[j]) {
                continue;
            }
            // two pads join only when they overlap by more than PAD_JOIN_MIN (tangent pads stay apart)
            let both_pads = matches!((items[i], items[j]), (LenItem::Pad(_), LenItem::Pad(_)));
            let hit = shapes[i].iter().any(|(la, sa)| {
                shapes[j].iter().any(|(lb, sb)| la == lb && if both_pads { crate::geom::pads_joined(sa, sb) } else { !shape_ge(sa, sb, 0) })
            });
            if hit {
                adj[i].push(j);
                adj[j].push(i);
            }
        }
    }
    // neighbour order (KiCad: CN_ITEM::m_connected sorted by pointer); PCBR_FT_ORDER=desc reverses ours
    if std::env::var("PCBR_FT_ORDER").is_ok_and(|v| v == "desc") {
        for a in adj.iter_mut() {
            a.sort_unstable_by(|x, y| y.cmp(x));
        }
    }
    NetGraph { items, adj }
}

/// The CN components of a net's pads over `routes` (KiCad's connectivity rules, as `net_graph`: pads on their
/// connection layers, tangent pads apart): one component id per pad of `b.net_pads[net]`, in that order; equal ids
/// are connected.
pub fn pad_components(b: &Board, routes: &Routes, net: NetId) -> Vec<usize> {
    let mut flash: Vec<Option<u64>> = vec![None; routes.vias.len()];
    for &(vi, m) in &routes.vflash {
        if vi < flash.len() {
            flash[vi] = Some(m);
        }
    }
    let mut arc_of: Vec<Option<(usize, usize)>> = vec![None; routes.tracks.len()];
    for &(t0, n, _) in &routes.arcs {
        if n > 0 && t0 + n <= arc_of.len() {
            for x in arc_of.iter_mut().skip(t0).take(n) {
                *x = Some((t0, n));
            }
        }
    }
    let g = net_graph(b, routes, &flash, net, &arc_of);
    let mut comp = vec![usize::MAX; g.items.len()];
    for s in 0..g.items.len() {
        if comp[s] != usize::MAX {
            continue;
        }
        comp[s] = s;
        let mut st = vec![s];
        while let Some(x) = st.pop() {
            for &y in &g.adj[x] {
                if comp[y] == usize::MAX {
                    comp[y] = s;
                    st.push(y);
                }
            }
        }
    }
    let at: std::collections::HashMap<usize, usize> =
        g.items.iter().enumerate().filter_map(|(i, it)| if let LenItem::Pad(p) = it { Some((*p, i)) } else { None }).collect();
    b.net_pads[net as usize].iter().map(|&pi| comp[at[&(pi as usize)]]).collect()
}

/// Open pad groups of a net over `routes`: the number of CN components its pads fall into, less one (0: every pad
/// of the net is connected, KiCad's connectivity rules as `pad_components`; a net without pads: 0).
pub fn net_open(b: &Board, routes: &Routes, net: NetId) -> usize {
    let mut c = pad_components(b, routes, net);
    c.sort_unstable();
    c.dedup();
    c.len().saturating_sub(1)
}

/// KiCad `FROM_TO_CACHE::uniquePathBetweenNodes`: BFS over whole paths; a neighbour is skipped when it is on the
/// current path or on any path still queued; the second path reaching `v` ends the search (multiple paths, that
/// second path is kept). Returns (path, unique) or None.
fn unique_path(adj: &[Vec<usize>], u: usize, v: usize) -> Option<(Vec<usize>, bool)> {
    let mut q: std::collections::VecDeque<Vec<usize>> = std::collections::VecDeque::new();
    q.push_back(vec![u]);
    let mut found: Option<Vec<usize>> = None;
    let mut steps = 0usize;
    while let Some(path) = q.pop_front() {
        steps += 1;
        if steps > 2_000_000 {
            break;
        }
        let last = *path.last().unwrap();
        if last == v {
            if found.is_some() {
                return Some((path, false));
            }
            found = Some(path.clone());
        }
        for &ci in &adj[last] {
            if path.contains(&ci) || q.iter().any(|p| p.contains(&ci)) {
                continue;
            }
            let mut np = path.clone();
            np.push(ci);
            q.push_back(np);
        }
    }
    found.map(|p| (p, true))
}

fn pad_names(b: &Board, pi: usize) -> [String; 2] {
    let p = &b.pads[pi];
    let r = &b.fps[p.fp as usize].reference;
    [format!("{}-{}", r, p.num), r.clone()]
}

/// KiCad 9 length rules (`LRULE`): each track, arc, via and pad of a rule net gets its winning rule (highest k whose
/// term holds; a `fromTo` term holds iff the item lies on a cached from-to path, `FROM_TO_CACHE::cacheFromToPaths`:
/// every pad whose `REF-NUM` or `REF` matches `from`, the one connected pad matching `to` (two matches = rejected),
/// the unique-path BFS between them); per (rule, net) the items' lengths are summed as KiCad does.
pub fn rule_lengths(b: &Board, routes: &Routes) -> Vec<RuleLen> {
    let mut out = Vec::new();
    let lr: Vec<_> = b.lrules.iter().filter(|r| r.typ == "length").collect();
    if lr.is_empty() {
        return out;
    }
    let mut flash: Vec<Option<u64>> = vec![None; routes.vias.len()];
    for &(vi, m) in &routes.vflash {
        if vi < flash.len() {
            flash[vi] = Some(m);
        }
    }
    let mut arc_of: Vec<Option<(usize, usize)>> = vec![None; routes.tracks.len()];
    for &(t0, n, _) in &routes.arcs {
        if n > 0 && t0 + n <= arc_of.len() {
            for x in arc_of.iter_mut().skip(t0).take(n) {
                *x = Some((t0, n));
            }
        }
    }
    let tl = kicad_track_lengths(routes);
    let vl = kicad_via_lengths(b, routes);
    let mut nets: Vec<NetId> = lr.iter().flat_map(|r| r.nets.iter().copied()).filter(|&n| n != 0).collect();
    nets.sort_unstable();
    nets.dedup();
    for net in nets {
        let g = net_graph(b, routes, &flash, net, &arc_of);
        let pad_node: Vec<(usize, usize)> =
            g.items.iter().enumerate().filter_map(|(i, it)| if let LenItem::Pad(p) = it { Some((*p, i)) } else { None }).collect();
        // connected components (GetConnectedItems: the clusters of the pad)
        let mut comp = vec![usize::MAX; g.items.len()];
        for s in 0..g.items.len() {
            if comp[s] != usize::MAX {
                continue;
            }
            let mut st = vec![s];
            comp[s] = s;
            while let Some(x) = st.pop() {
                for &y in &g.adj[x] {
                    if comp[y] == usize::MAX {
                        comp[y] = s;
                        st.push(y);
                    }
                }
            }
        }
        // on-path sets per distinct (from, to) of this net's rules
        let mut ft_sets: Vec<((String, String), Vec<bool>)> = Vec::new();
        for r in &lr {
            let Some(ft) = &r.from_to else { continue };
            if r.nets.binary_search(&net).is_err() || ft_sets.iter().any(|(k, _)| k == ft) {
                continue;
            }
            let mut on = vec![false; g.items.len()];
            for &(pf, nf) in &pad_node {
                for name in pad_names(b, pf) {
                    if !wild_match(&ft.0, &name) {
                        continue;
                    }
                    let mut count = 0;
                    let mut to: Option<usize> = None;
                    for &(pt, nt) in &pad_node {
                        if nt == nf || comp[nt] != comp[nf] {
                            continue;
                        }
                        for nm in pad_names(b, pt) {
                            if wild_match(&ft.1, &nm) {
                                count += 1;
                                to = Some(nt);
                            }
                        }
                    }
                    if count >= 2 {
                        to = None;
                    }
                    let Some(nt) = to else { continue };
                    if let Some((path, _unique)) = unique_path(&g.adj, nf, nt) {
                        for x in path {
                            on[x] = true;
                        }
                    }
                }
            }
            ft_sets.push((ft.clone(), on));
        }
        // winning rule per item, sums per rule
        let mut sums: Vec<(usize, f64, usize)> = Vec::new(); // (index in lr, total, items)
        for (i, it) in g.items.iter().enumerate() {
            let layers: u64 = match *it {
                LenItem::Track(ti) | LenItem::Arc(ti, _) => crate::board::layer_bit(routes.tracks[ti].layer),
                LenItem::Via(vi) => {
                    let sp = &b.spans[routes.vias[vi].span as usize];
                    (sp.top..=sp.bot).fold(0u64, |m, l| m | crate::board::layer_bit(l))
                }
                LenItem::Pad(pi) => b.pads[pi].layers,
            };
            let mut best: Option<usize> = None;
            for (ri, r) in lr.iter().enumerate() {
                if r.nets.binary_search(&net).is_err() || r.layers & layers == 0 {
                    continue;
                }
                let ok = match &r.from_to {
                    None => true,
                    Some(ft) => ft_sets.iter().find(|(k, _)| k == ft).is_some_and(|(_, on)| on[i]),
                };
                if ok && best.map_or(true, |bi| lr[bi].k <= r.k) {
                    best = Some(ri);
                }
            }
            let Some(ri) = best else { continue };
            let l = match *it {
                LenItem::Track(ti) => tl[ti],
                LenItem::Arc(t0, n) => tl[t0] * n as f64,
                LenItem::Via(vi) => vl[vi],
                // KiCad 9 `totalPadToDie`: the pads among the rule's items (every pad of the net for a whole-net
                // rule, the pads on the from-to path for a fromTo rule)
                LenItem::Pad(pi) => b.pads[pi].die as f64,
            };
            match sums.iter_mut().find(|s| lr[s.0].k == lr[ri].k) {
                Some(s) => {
                    s.1 += l;
                    s.2 += 1;
                }
                None => sums.push((ri, l, 1)),
            }
        }
        for (ri, total, items) in sums {
            let r = lr[ri];
            let violation = match (r.min, r.max) {
                (Some(mn), _) if total < mn as f64 => true,
                (_, Some(mx)) if total > mx as f64 => true,
                _ => false,
            };
            out.push(RuleLen { k: r.k, name: r.name.clone(), net, total, items, min: r.min, max: r.max, violation });
        }
    }
    out.sort_by_key(|x| (x.k, x.net));
    out
}

/// Debug view of one net's from-to graph (PCBR_FT_DEBUG=<net id>): items, edges, paths.
pub fn dbg_fromto(b: &Board, routes: &Routes, net: NetId) -> String {
    let mut flash: Vec<Option<u64>> = vec![None; routes.vias.len()];
    for &(vi, m) in &routes.vflash {
        if vi < flash.len() {
            flash[vi] = Some(m);
        }
    }
    let mut arc_of: Vec<Option<(usize, usize)>> = vec![None; routes.tracks.len()];
    for &(t0, n, _) in &routes.arcs {
        if n > 0 && t0 + n <= arc_of.len() {
            for x in arc_of.iter_mut().skip(t0).take(n) {
                *x = Some((t0, n));
            }
        }
    }
    let g = net_graph(b, routes, &flash, net, &arc_of);
    let mut s = String::new();
    for (i, it) in g.items.iter().enumerate() {
        let name = match *it {
            LenItem::Pad(p) => pad_names(b, p)[0].clone(),
            LenItem::Track(t) => format!("T{}", t),
            LenItem::Arc(t, n) => format!("A{}+{}", t, n),
            LenItem::Via(v) => format!("V{}", v),
        };
        s.push_str(&format!("FT {} {} -> {:?}\n", i, name, g.adj[i]));
    }
    for r in b.lrules.iter().filter(|r| r.nets.binary_search(&net).is_ok()) {
        let Some(ft) = &r.from_to else { continue };
        for (nf, it) in g.items.iter().enumerate() {
            let LenItem::Pad(pf) = *it else { continue };
            if !pad_names(b, pf).iter().any(|n| wild_match(&ft.0, n)) {
                continue;
            }
            for (nt, it2) in g.items.iter().enumerate() {
                let LenItem::Pad(pt) = *it2 else { continue };
                if nt == nf || !pad_names(b, pt).iter().any(|n| wild_match(&ft.1, n)) {
                    continue;
                }
                let p = unique_path(&g.adj, nf, nt);
                s.push_str(&format!("FTPATH k{} {} -> {}: {:?}\n", r.k, pad_names(b, pf)[0], pad_names(b, pt)[0], p));
            }
        }
    }
    s
}

// ---------------------------------------------------------------------------- KiCad integer helpers

/// KiCad `rescale(a, b, c)` = a*b/c rounded half away from zero.
fn rescale(a: i64, b: i64, c: i64) -> i64 {
    if c == 0 {
        return 0;
    }
    let neg = (a < 0) ^ (b < 0) ^ (c < 0);
    let (a, b, c) = ((a as i128).abs(), (b as i128).abs(), (c as i128).abs());
    let r = (a * b + c / 2) / c;
    (if neg { -r } else { r }) as i64
}

/// KiCad 9 `SEG::Intersect(aSeg, false, /*aLines*/ true)` is empty: the lines are exactly parallel, or their
/// intersection point lies outside the int32 coordinate range (`SEG::intersects` overflow guard) — so nearly parallel
/// segments (45° tracks off by 1 nm) count as parallel for diff-pair coupling (WREN: 32 coupled pairs).
fn lines_dont_meet(pa: Pt, pb: Pt, na: Pt, nb: Pt) -> bool {
    let e = (pb.x as i128 - pa.x as i128, pb.y as i128 - pa.y as i128);
    let f = (nb.x as i128 - na.x as i128, nb.y as i128 - na.y as i128);
    let ac = (na.x as i128 - pa.x as i128, na.y as i128 - pa.y as i128);
    let d = f.0 * e.1 - f.1 * e.0;
    if d == 0 {
        return true;
    }
    let q = e.0 * ac.1 - e.1 * ac.0;
    let rs = |num: i128, val: i128, den: i128| -> i128 {
        let neg = (num < 0) ^ (val < 0) ^ (den < 0);
        let (a, b, c) = (num.abs(), val.abs(), den.abs());
        // a * b fits: |q| < 2^66, |f| < 2^33
        let r = (a * b + c / 2) / c;
        if neg {
            -r
        } else {
            r
        }
    };
    let x = na.x as i128 + rs(q, f.0, d);
    let y = na.y as i128 + rs(q, f.1, d);
    x.abs() > i32::MAX as i128 || y.abs() > i32::MAX as i128
}

#[inline]
fn dot(a: Pt, b: Pt) -> i64 {
    a.x * b.x + a.y * b.y
}

#[inline]
fn sub(a: Pt, b: Pt) -> Pt {
    Pt::new(a.x - b.x, a.y - b.y)
}

fn line_project(a: Pt, b: Pt, p: Pt) -> Pt {
    let d = sub(b, a);
    let l2 = dot(d, d);
    if l2 == 0 {
        return a;
    }
    let t = dot(d, sub(p, a));
    Pt::new(a.x + rescale(t, d.x, l2), a.y + rescale(t, d.y, l2))
}

fn nearest_point(a: Pt, b: Pt, p: Pt) -> Pt {
    let d = sub(b, a);
    let l2 = dot(d, d);
    if l2 == 0 {
        return a;
    }
    let t = dot(d, sub(p, a));
    if t < 0 {
        return a;
    }
    if t > l2 {
        return b;
    }
    Pt::new(a.x + rescale(t, d.x, l2), a.y + rescale(t, d.y, l2))
}

/// KiCad `VECTOR2I::EuclideanNorm()` (rounded).
fn enorm(v: Pt) -> i64 {
    if v.x.abs() == v.y.abs() {
        return (v.x.abs() as f64 * std::f64::consts::SQRT_2).round() as i64;
    }
    if v.x == 0 {
        return v.y.abs();
    }
    if v.y == 0 {
        return v.x.abs();
    }
    (v.x as f64).hypot(v.y as f64).round() as i64
}

fn seg_cross(a: Pt, b: Pt, c: Pt, d: Pt) -> bool {
    crate::geom::dist::seg_intersect(a, b, c, d)
}

/// KiCad `SEG::NearestPoints`: (point on self, point on other, squared distance).
fn nearest_points(a: Pt, b: Pt, c: Pt, d: Pt) -> (Pt, Pt, i64) {
    if seg_cross(a, b, c, d) {
        return (a, a, 0);
    }
    let cand = [(a, nearest_point(c, d, a)), (b, nearest_point(c, d, b)), (nearest_point(a, b, c), c), (nearest_point(a, b, d), d)];
    let mut best = (cand[0].0, cand[0].1, i64::MAX);
    for (p, q) in cand {
        let v = sub(p, q);
        let d2 = dot(v, v);
        if d2 < best.2 {
            best = (p, q, d2);
        }
    }
    best
}

/// KiCad `commonParallelProjection(p, n)` for segments: clipped P and N segments, or None.
fn common_parallel_projection(pa: Pt, pb: Pt, na: Pt, nb: Pt) -> Option<((Pt, Pt), (Pt, Pt))> {
    let pa_n = line_project(pa, pb, na);
    let pb_n = line_project(pa, pb, nb);
    let tc = |q: Pt| dot(sub(pb, pa), sub(q, pa));
    let (mut t_a, mut t_b) = (0i64, tc(pb));
    let (mut tp_a, mut tp_b) = (tc(pa_n), tc(pb_n));
    if t_b < t_a {
        std::mem::swap(&mut t_a, &mut t_b);
    }
    if tp_b < tp_a {
        std::mem::swap(&mut tp_a, &mut tp_b);
    }
    if t_b <= tp_a || t_a >= tp_b {
        return None;
    }
    let mut tv = [0i64, tc(pb), tc(pa_n), tc(pb_n)];
    tv.sort_unstable();
    let l2 = dot(sub(pb, pa), sub(pb, pa));
    let dp = sub(pb, pa);
    let c_a = Pt::new(pa.x + rescale(dp.x, tv[1], l2), pa.y + rescale(dp.y, tv[1], l2));
    let c_b = Pt::new(pa.x + rescale(dp.x, tv[2], l2), pa.y + rescale(dp.y, tv[2], l2));
    Some(((c_a, c_b), (line_project(na, nb, c_a), line_project(na, nb, c_b))))
}

/// One coupled P/N segment pair (track indices in the routes file).
#[derive(Clone, Debug)]
pub struct DpCoupled {
    pub tp: usize,
    pub tn: usize,
    pub layer: LayerId,
    /// KiCad `computedGap` (integer nm)
    pub gap: i64,
    /// clipped N length (KiCad `coupledN.Length()`)
    pub len_n: i64,
}

#[derive(Clone, Debug, Default)]
pub struct DpResult {
    pub coupled: Vec<DpCoupled>,
    pub total_p: i64,
    pub total_n: i64,
    /// sum of `len_n` over the coupled pairs whose gap passes the window
    pub total_coupled: i64,
    pub uncoupled: i64,
}

/// KiCad `DpCoupledNet` / `MatchDpSuffix`: (sign, base, partner name).
pub fn match_dp_suffix(name: &str) -> Option<(i32, String, String)> {
    let ch: Vec<char> = name.chars().collect();
    let mut count = 0usize;
    let mut rv = 0;
    let mut comp = ' ';
    for &c in ch.iter().rev() {
        count += 1;
        if c.is_ascii_digit() || c == '_' {
            continue;
        }
        match c {
            '+' => (comp, rv) = ('-', 1),
            '-' => (comp, rv) = ('+', -1),
            'N' => (comp, rv) = ('P', -1),
            'P' => (comp, rv) = ('N', 1),
            _ => {}
        }
        break;
    }
    if rv == 0 {
        return None;
    }
    let base: String = ch[..ch.len() - count].iter().collect();
    let tail: String = ch[ch.len() - count + 1..].iter().collect();
    Some((rv, base.clone(), format!("{}{}{}", base, comp, tail)))
}

/// Diff pairs of the board by net name: (P net, N net).
pub fn diff_pairs(chk: &Checker) -> Vec<(NetId, NetId)> {
    let b = &chk.board;
    let mut out = Vec::new();
    for (i, n) in b.nets.iter().enumerate() {
        if let Some((1, _, partner)) = match_dp_suffix(&n.name) {
            if let Some(j) = b.net_by_name(&partner) {
                out.push((i as NetId, j));
            }
        }
    }
    out
}

// ---------------------------------------------------------------------------- KiCad arc helpers (diff pairs)

/// KiCad `EDA_ANGLE(VECTOR2)` in degrees (special cases for axis and diagonal vectors, then atan2).
fn eda_angle(x: f64, y: f64) -> f64 {
    if x == 0.0 && y == 0.0 {
        0.0
    } else if y == 0.0 {
        if x >= 0.0 {
            0.0
        } else {
            -180.0
        }
    } else if x == 0.0 {
        if y >= 0.0 {
            90.0
        } else {
            -90.0
        }
    } else if x == y {
        if x >= 0.0 {
            45.0
        } else {
            -135.0
        }
    } else if x == -y {
        if x >= 0.0 {
            -45.0
        } else {
            135.0
        }
    } else {
        y.atan2(x) * 180.0 / std::f64::consts::PI
    }
}

/// `EDA_ANGLE::Normalize()`: [0, 360).
fn norm360(mut a: f64) -> f64 {
    while a < -0.0 {
        a += 360.0;
    }
    while a >= 360.0 {
        a -= 360.0;
    }
    a
}

/// KiCad `RotatePoint(point, centre, angle)` (integer result, exact quarter turns).
fn rotate_point(p: Pt, c: Pt, angle_deg: f64) -> Pt {
    let a = norm360(angle_deg);
    let (x, y) = ((p.x - c.x) as f64, (p.y - c.y) as f64);
    let (rx, ry) = if a == 0.0 {
        (x, y)
    } else if a == 90.0 {
        (y, -x)
    } else if a == 180.0 {
        (-x, -y)
    } else if a == 270.0 {
        (-y, x)
    } else {
        let (s, co) = (a.to_radians().sin(), a.to_radians().cos());
        ((y * s + x * co).round(), (y * co - x * s).round())
    };
    Pt::new(c.x + rx as i64, c.y + ry as i64)
}

/// One human arc track as KiCad sees it (`PCB_ARC`): chords `t0 .. t0+n` of the routes file.
#[derive(Clone, Copy, Debug)]
struct ArcItem {
    t0: usize,
    a: Pt,
    m: Pt,
    b: Pt,
    layer: LayerId,
    width: i64,
}

impl ArcItem {
    fn center(&self) -> Pt {
        arc_center(self.a, self.m, self.b).unwrap_or(self.m)
    }
    fn radius(&self) -> f64 {
        seg_len(self.center(), self.a).min(i32::MAX as f64 / 2.0)
    }
    /// `PCB_ARC::IsCCW()`: (end - start) x (mid - start) < 0.
    fn is_ccw(&self) -> bool {
        let (e, m) = (sub(self.b, self.a), sub(self.m, self.a));
        (e.x as i128) * (m.y as i128) - (e.y as i128) * (m.x as i128) < 0
    }
}

/// KiCad 9 `commonParallelProjection(PCB_ARC p, PCB_ARC n, pClip, nClip)`: the clipped arcs as
/// (centre, radius, absolute start angle of the CCW clip, clip angle) for P and N, or None.
fn arc_projection(p: &ArcItem, n: &ArcItem) -> Option<((Pt, f64, f64), (Pt, f64, f64), f64)> {
    let (pc, nc) = (p.center(), n.center());
    let (pr, nr) = (p.radius(), n.radius());
    let (pccw, nccw) = (p.is_ccw(), n.is_ccw());
    if (pr - nr).abs() / pr.max(nr) > 0.5 || seg_len(pc, nc) > pr.max(nr) * 0.5 {
        return None;
    }
    let (mut ps, mut pe, mut ns, mut ne) = (p.a, p.b, n.a, n.b);
    if !pccw {
        std::mem::swap(&mut ps, &mut pe);
    }
    if !nccw {
        std::mem::swap(&mut ns, &mut ne);
    }
    // SHAPE_ARC(start, mid, end, 0); GetStartAngle / GetEndAngle use the arc's own (integer) centre
    let ang = |q: Pt, c: Pt| norm360(eda_angle((q.x - c.x) as f64, (q.y - c.y) as f64));
    let p_start = ang(ps, arc_center(ps, p.m, pe).unwrap_or(pc));
    // Rotate(p_start, centre) of start, mid, end (KiCad's RotatePoint turns by -angle in atan2 terms)
    let (ps2, pm2, pe2) = (rotate_point(ps, pc, p_start), rotate_point(p.m, pc, p_start), rotate_point(pe, pc, p_start));
    let (ns2, nm2, ne2) = (rotate_point(ns, nc, p_start), rotate_point(n.m, nc, p_start), rotate_point(ne, nc, p_start));
    let pc2 = arc_center(ps2, pm2, pe2).unwrap_or(pc);
    let nc2 = arc_center(ns2, nm2, ne2).unwrap_or(nc);
    let p_end = ang(pe2, pc2);
    let n_start = ang(ns2, nc2);
    let n_end = ang(ne2, nc2);
    if n_start >= p_end || n_end <= 0.0 {
        return None;
    }
    let clip_start = n_start.max(0.0);
    let clip_end = p_end.min(n_end);
    let total = clip_end - clip_start;
    let (cs, ce) = (norm360(clip_start + p_start), norm360(clip_end + p_start));
    if total <= 0.001 {
        return None;
    }
    // clip arcs start at clip_start (CCW) or clip_end (CW, swept backwards): same geometry, same length
    let p0 = if pccw { cs } else { ce };
    let n0 = if nccw { cs } else { ce };
    let pl = pr * total.to_radians();
    let nl = nr * total.to_radians();
    if pl < 1.0 || nl < 1.0 {
        return None;
    }
    let p_start_abs = if pccw { p0 } else { p0 - total };
    let n_start_abs = if nccw { n0 } else { n0 - total };
    Some(((pc, pr, p_start_abs), (nc, nr, n_start_abs), total))
}

/// Point at absolute angle `deg` on the circle (centre, radius), KiCad rounding.
fn arc_pt(c: Pt, r: f64, deg: f64) -> Pt {
    let a = deg.to_radians();
    Pt::new(c.x + (r * a.cos()).round() as i64, c.y + (r * a.sin()).round() as i64)
}

/// KiCad 9 diff-pair coupling of nets `p`, `n` in `routes` (loaded in `chk` as `ids`): straight segments with
/// segments, arcs with arcs. `gap_win` = (min, max) of the gap constraint (`None` = no gap constraint; negative
/// minimums are honoured), `eps` = KiCad DRC epsilon.
pub fn diff_pair(chk: &Checker, routes: &Routes, ids: &[crate::index::ItemId], p: NetId, n: NetId, gap_win: Option<(Option<i64>, Option<i64>)>, eps: i64) -> DpResult {
    let mut res = DpResult::default();
    let mut arc_member = vec![false; routes.tracks.len()];
    let mut arcs: Vec<ArcItem> = Vec::new();
    for &(t0, k, m) in &routes.arcs {
        if k == 0 || t0 + k > routes.tracks.len() {
            continue;
        }
        for x in arc_member.iter_mut().skip(t0).take(k) {
            *x = true;
        }
        let t = &routes.tracks[t0];
        arcs.push(ArcItem { t0, a: t.a, m, b: routes.tracks[t0 + k - 1].b, layer: t.layer, width: t.width });
    }
    let ps: Vec<usize> = (0..routes.tracks.len()).filter(|&i| routes.tracks[i].net == p).collect();
    let ns: Vec<usize> = (0..routes.tracks.len()).filter(|&i| routes.tracks[i].net == n).collect();
    let pa: Vec<&ArcItem> = arcs.iter().filter(|a| routes.tracks[a.t0].net == p).collect();
    let na: Vec<&ArcItem> = arcs.iter().filter(|a| routes.tracks[a.t0].net == n).collect();
    // C++ `int += double` over KiCad's items (each arc once): the running sum is truncated after every addition
    for (net_items, net_arcs, tot) in [(&ps, &pa, &mut res.total_p), (&ns, &na, &mut res.total_n)] {
        for &i in net_items.iter() {
            if !arc_member[i] {
                *tot = (*tot as f64 + seg_len(routes.tracks[i].a, routes.tracks[i].b)) as i64;
            }
        }
        for a in net_arcs.iter() {
            *tot = (*tot as f64 + arc_len(a.a, a.m, a.b)) as i64;
        }
    }
    let gap_ok = |gap: i64| match gap_win {
        Some((lo, hi)) => !(lo.is_some_and(|lo| gap < lo - eps) || hi.is_some_and(|hi| gap > hi + eps)),
        None => true,
    };
    // routed item of every arc chord -> its arc (index into routes.arcs): the obstacle tests treat an arc as one item
    let mut chord_arc: std::collections::HashMap<crate::index::ItemId, usize> = std::collections::HashMap::new();
    for (ai, &(t0, k, _)) in routes.arcs.iter().enumerate() {
        if k == 0 || t0 + k > routes.tracks.len() || t0 + k > ids.len() {
            continue;
        }
        for &id in &ids[t0..t0 + k] {
            chord_arc.insert(id, ai);
        }
    }
    // arcs with arcs (`extractDiffPairCoupledItems`, arc branch): every candidate pair, obstacle test between the
    // clipped arcs' mid points ignoring all tracks / vias of both nets
    for ap in &pa {
        for an in &na {
            if ap.layer != an.layer || arc_len(ap.a, ap.m, ap.b) <= 2.0 || arc_len(an.a, an.m, an.b) <= 2.0 {
                continue;
            }
            let d = sub(ap.center(), an.center());
            if (d.x as i128) * (d.x as i128) + (d.y as i128) * (d.y as i128) >= (ap.width as i128) * (ap.width as i128) {
                continue;
            }
            let Some(((pc, pr, p0), (nc, nr, n0), total)) = arc_projection(ap, an) else { continue };
            // nearest points of two (near-)concentric clipped arcs: over the common angular range, |rP - rN| corrected
            // for the centre offset; endpoints checked against the other circle
            let mut best = f64::MAX;
            for k in 0..=16 {
                let deg = p0 + total * k as f64 / 16.0;
                let q = arc_pt(pc, pr, deg);
                let dn = (seg_len(nc, q) - nr).abs();
                best = best.min(dn);
                let deg_n = n0 + total * k as f64 / 16.0;
                let qn = arc_pt(nc, nr, deg_n);
                best = best.min((seg_len(pc, qn) - pr).abs());
            }
            let d2 = (best * best).round() as i64;
            let gap = (d2 as f64).sqrt() as i64 - (ap.width + an.width) / 2;
            let mp = arc_pt(pc, pr, p0 + total / 2.0);
            let mn = arc_pt(nc, nr, n0 + total / 2.0);
            if obstructed_arc(chk, &chord_arc, ap, an, p, n, mp, mn, routes) {
                continue;
            }
            let len_n = (nr * total.to_radians()) as i64;
            if gap_ok(gap) {
                res.total_coupled += len_n;
            }
            res.coupled.push(DpCoupled { tp: ap.t0, tn: an.t0, layer: ap.layer, gap, len_n });
        }
    }
    for &ip in &ps {
        if arc_member[ip] {
            continue; // arcs couple only with arcs (above)
        }
        let tp = &routes.tracks[ip];
        let mut cands = Vec::new();
        for &inn in &ns {
            if arc_member[inn] {
                continue;
            }
            let tn = &routes.tracks[inn];
            if tn.layer != tp.layer {
                continue;
            }
            let (e, f) = (sub(tp.b, tp.a), sub(tn.b, tn.a));
            if dot(e, e) <= 2 || dot(f, f) <= 2 {
                continue;
            }
            if !lines_dont_meet(tp.a, tp.b, tn.a, tn.b) {
                continue;
            }
            let Some(((ca, cb), (cna, cnb))) = common_parallel_projection(tp.a, tp.b, tn.a, tn.b) else { continue };
            let (np, nn, d2) = nearest_points(ca, cb, cna, cnb);
            let gap = (d2 as f64).sqrt() as i64 - (tp.width + tn.width) / 2;
            cands.push((inn, ca, cb, cna, cnb, np, nn, gap));
        }
        for (inn, ca, cb, cna, cnb, np, nn, gap) in cands {
            if obstructed(chk, ids, &chord_arc, ip, inn, routes, (ca, cb), (cna, cnb), np, nn) {
                continue;
            }
            let len_n = enorm(sub(cnb, cna));
            if gap_ok(gap) {
                res.total_coupled += len_n;
            }
            res.coupled.push(DpCoupled { tp: ip, tn: inn, layer: tp.layer, gap, len_n });
        }
    }
    res.uncoupled = res.total_p.max(res.total_n) - res.total_coupled;
    res
}

/// Arc branch of KiCad's obstacle test: the segment between the clipped arcs' mid points must not touch copper on
/// the layer other than tracks / vias / arcs of either net and pads a parent arc exits.
#[allow(clippy::too_many_arguments)]
fn obstructed_arc(chk: &Checker, chord_arc: &std::collections::HashMap<crate::index::ItemId, usize>, ap: &ArcItem, an: &ArcItem, p: NetId, n: NetId, mp: Pt, mn: Pt, routes: &Routes) -> bool {
    let layer = ap.layer;
    let probe = Shape::Capsule { a: mn, b: mp, r: 0 };
    let bb: BBox = probe.bbox().inflate(1);
    let mut rid = Vec::new();
    chk.routed.query(layer, &bb, &mut rid);
    let mut seen_arcs: Vec<usize> = Vec::new();
    for id in rid {
        let Some(it) = chk.routed.get(id) else { continue };
        if it.net == p || it.net == n {
            continue;
        }
        // foreign arcs as KiCad's SHAPE_ARC, not as their chords
        if let Some(&ai) = chord_arc.get(&id) {
            if !seen_arcs.contains(&ai) {
                seen_arcs.push(ai);
                if arc_item(routes, ai).is_some_and(|arc| kicad_arc_collide(&arc, mn, mp)) {
                    return true;
                }
            }
            continue;
        }
        let s = match it.geom {
            RoutedGeom::Via { .. } if chk.via_flash(id) & crate::board::layer_bit(layer) == 0 => it.drill_shape().unwrap_or(it.shape()),
            _ => it.shape(),
        };
        if kicad_collide0(&probe, &s) {
            return true;
        }
    }
    let mut sid = Vec::new();
    chk.stat.query(layer, &bb, &mut sid);
    for s in sid {
        let st = &chk.board.statics[s as usize];
        match st.kind {
            crate::board::StaticKind::Copper { owner: crate::board::CuOwner::Zone(_), .. } => continue,
            crate::board::StaticKind::Copper { owner, .. } => {
                if let crate::board::CuOwner::Pad(pid) = owner {
                    let inside = |q: Pt| kicad_pad_hit(&chk.board, pid as usize, q);
                    if (inside(ap.a) ^ inside(ap.b)) || (inside(an.a) ^ inside(an.b)) {
                        continue;
                    }
                }
                if kicad_collide0(&probe, &st.shape) {
                    return true;
                }
            }
            _ => continue,
        }
    }
    false
}

/// Arc `ai` of the routes file as one item (first chord's start, the ARC record's mid point, last chord's end).
fn arc_item(routes: &Routes, ai: usize) -> Option<ArcItem> {
    let &(t0, k, m) = routes.arcs.get(ai)?;
    if k == 0 || t0 + k > routes.tracks.len() {
        return None;
    }
    let t = &routes.tracks[t0];
    Some(ArcItem { t0, a: t.a, m, b: routes.tracks[t0 + k - 1].b, layer: t.layer, width: t.width })
}

/// KiCad 9 `SHAPE_ARC::Collide(point, 0)`'s distance: to the arc's circle (integer centre `CalcArcCenter`, radius
/// |start - centre| in double), rounded, where the point's angle lies in the sweep, else to the nearer end point; a
/// point at the centre is at the radius.
fn kicad_arc_dist(arc: &ArcItem, q: Pt) -> i64 {
    let c = arc.center();
    let r = seg_len(c, arc.a);
    let d = seg_len(c, q);
    if d == 0.0 {
        return r.round() as i64;
    }
    let ang = |p: Pt| eda_angle((p.x - c.x) as f64, (p.y - c.y) as f64);
    let (a_s, a_m, a_e) = (ang(arc.a), ang(arc.m), ang(arc.b));
    let ccw = norm180(a_m - a_s) + norm180(a_e - a_m) > 0.0;
    let rot_pt = norm360(norm360(ang(q)) - norm360(a_s));
    let rot_end = norm360(norm360(a_e) - norm360(a_s));
    if (ccw && rot_pt > rot_end) || (!ccw && rot_pt < rot_end) {
        let ds = seg_len(arc.a, q).round() as i64;
        let de = seg_len(arc.b, q).round() as i64;
        return ds.min(de);
    }
    (d - r).abs().round() as i64
}

/// KiCad 9 `PCB_ARC::HitTest(p, 0)`: an end within width / 2 (`VECTOR2::Distance`, a double: H03 human FMC_IO_6, an
/// arc end 50000.4 nm from the coupled end of a 0.1 mm arc does not hit it, so the arc blocks T11578 / T11685), else
/// |(p - centre).EuclideanNorm() - radius| <= width / 2 with p's angle inside the sweep.
fn kicad_arc_hit(arc: &ArcItem, p: Pt) -> bool {
    let max_dist = (arc.width / 2) as f64;
    if seg_len(arc.a, p) <= max_dist || seg_len(arc.b, p) <= max_dist {
        return true;
    }
    let c = arc.center();
    let dist = seg_len(c, p).round();
    let radius = seg_len(c, arc.a);
    if (dist - radius).abs() > max_dist {
        return false;
    }
    let ang = |q: Pt| eda_angle((q.x - c.x) as f64, (q.y - c.y) as f64);
    let (a_s, a_m, a_e) = (ang(arc.a), ang(arc.m), ang(arc.b));
    let sweep = norm180(a_m - a_s) + norm180(a_e - a_m);
    let hit = norm360(ang(p) - norm360(a_s));
    if sweep < 0.0 {
        hit >= 360.0 + sweep
    } else {
        hit <= sweep
    }
}

/// KiCad 9 `SHAPE_ARC::Collide(seg, 0)` of a track arc with the zero-width probe `s0`-`s1`: candidate points = the
/// probe's crossings with the arc's circle, its nearest points to the centre and to both arc ends, and its two ends;
/// one collides when its `kicad_arc_dist` is <= width / 2 (inclusive, unlike circles and segments).
fn kicad_arc_collide(arc: &ArcItem, s0: Pt, s1: Pt) -> bool {
    let min_dist = arc.width / 2;
    let c = arc.center();
    let r = seg_len(c, arc.a);
    let mut cand: Vec<Pt> = Vec::with_capacity(7);
    let (dx, dy) = ((s1.x - s0.x) as f64, (s1.y - s0.y) as f64);
    let (fx, fy) = ((s0.x - c.x) as f64, (s0.y - c.y) as f64);
    let qa = dx * dx + dy * dy;
    if qa > 0.0 {
        let qb = 2.0 * (fx * dx + fy * dy);
        let qc = fx * fx + fy * fy - r * r;
        let disc = qb * qb - 4.0 * qa * qc;
        if disc >= 0.0 {
            let sq = disc.sqrt();
            for t in [(-qb - sq) / (2.0 * qa), (-qb + sq) / (2.0 * qa)] {
                if (0.0..=1.0).contains(&t) {
                    cand.push(Pt::new((s0.x as f64 + t * dx).round() as i64, (s0.y as f64 + t * dy).round() as i64));
                }
            }
        }
    }
    cand.extend([nearest_point(s0, s1, c), nearest_point(s0, s1, arc.a), nearest_point(s0, s1, arc.b), s0, s1]);
    cand.iter().any(|&q| kicad_arc_dist(arc, q) <= min_dist)
}

/// KiCad `SHAPE::Collide(probe, 0)` for the zero-width obstacle probe: circles, segments and round rects (KiCad: rect +
/// segments of width 2r) collide only when strictly closer than their radius (`dist_sq < r^2`); rects and polygons
/// also when they touch. H19 SYZYGY1.D0 (human copper): a via exactly tangent to the probe does not block.
/// Circles and segments use KiCad's integer distance: `SEG::NearestPoint` rounds the foot point to nm, so an item
/// 0.4 nm beyond tangency in exact arithmetic can be closer than its radius in KiCad's (H03 human FMC_IO_6: a P
/// track end 50000.4 nm from the probe blocks T11578 / T11685).
fn kicad_collide0(probe: &Shape, s: &Shape) -> bool {
    if let Shape::Capsule { a: p0, b: p1, r: 0 } = *probe {
        match *s {
            // SHAPE_CIRCLE::Collide(SEG): |NearestPoint(centre) - centre|^2 < r^2 (or 0)
            Shape::Circle { c, r } => {
                let v = sub(nearest_point(p0, p1, c), c);
                let d2 = dot(v, v) as i128;
                return d2 == 0 || d2 < (r as i128) * (r as i128);
            }
            // SHAPE_SEGMENT::Collide(SEG): SEG::SquaredDistance(SEG) (0 when they cross) < (w / 2)^2 (or 0)
            Shape::Capsule { a, b, r } if r > 0 => {
                let d2 = nearest_points(p0, p1, a, b).2 as i128;
                return d2 == 0 || d2 < (r as i128) * (r as i128);
            }
            _ => {}
        }
    }
    if s.radius() > 0 {
        !shape_ge(probe, s, 0)
    } else {
        shapes_touch(probe, s)
    }
}

/// KiCad 9 `GetArcToSegmentCount(radius, maxError, FULL_CIRCLE)`.
fn arc_seg_count(r: i64, err: i64) -> i64 {
    let (r, e) = (r.max(1) as f64, err.max(1) as f64);
    let inc = (180.0 / std::f64::consts::PI * (1.0 - e / r).clamp(-1.0, 1.0).acos() * 2.0).min(45.0);
    ((360.0 / inc).round() as i64).max(2)
}

/// The board's `m_MaxError` (RULE `max_error` if the file has it, else KiCad's ARC_HIGH_DEF = 5 µm).
fn kicad_max_error(b: &Board) -> i64 {
    b.rules.all.iter().find(|(k, _)| k == "max_error").map_or(5000, |&(_, v)| v)
}

/// KiCad `RotatePoint(pt, angle)` (degrees): x' = x cos + y sin, y' = y cos - x sin, rounded.
fn kicad_rotate(x: f64, y: f64, deg: f64) -> (f64, f64) {
    let (s, c) = deg.to_radians().sin_cos();
    ((x * c + y * s).round(), (y * c - x * s).round())
}

/// One pad copper primitive as KiCad's `GetEffectivePolygon(layer, ERROR_INSIDE)` builds it (vertices on the true
/// circles): circles and ovals `TransformCircle/OvalToPolygon` (max(16, n) segments per circle rounded up to a multiple
/// of 8, vertices at odd multiples of half a step), round rects `CornerListToPolygon` (max(16, n) per circle, arcs from
/// (step + last partial step) / 2). Polygons with r <= 1 (rects, rotated rects, chamfered rects, custom pads) as written.
fn kicad_inside_rings(s: &Shape, err: i64) -> Vec<Vec<Pt>> {
    let rp = |x: f64, y: f64| Pt::new(x.round() as i64, y.round() as i64);
    match s {
        Shape::Circle { c, r } => {
            let n = (arc_seg_count(*r, err).max(16) + 7) / 8 * 8;
            let d = 360.0 / n as f64;
            let mut ring = Vec::with_capacity(n as usize);
            let mut a = d / 2.0;
            while a < 360.0 {
                let (x, y) = kicad_rotate(*r as f64, 0.0, a);
                ring.push(Pt::new(c.x + x as i64, c.y + y as i64));
                a += d;
            }
            vec![ring]
        }
        Shape::Capsule { a, b, r } => {
            let n = (arc_seg_count(*r, err).max(16) + 7) / 8 * 8;
            let d = 360.0 / n as f64;
            let (mut sp, mut ep) = (*a, sub(*b, *a));
            if ep.x < 0 {
                ep = sub(*a, *b);
                sp = *b;
            }
            let len = (ep.x as f64).hypot(ep.y as f64).round();
            let rr = *r as f64;
            let mut loc: Vec<(f64, f64)> = vec![(len, rr)];
            let mut t = d / 2.0;
            while t < 180.0 {
                let (x, y) = kicad_rotate(0.0, rr, t);
                loc.push((x + len, y));
                t += d;
            }
            loc.push((len, -rr));
            loc.push((0.0, -rr));
            let mut t = d / 2.0;
            while t < 180.0 {
                loc.push(kicad_rotate(0.0, -rr, t));
                t += d;
            }
            loc.push((0.0, rr));
            let (sn, cs) = (ep.y as f64).atan2(ep.x as f64).sin_cos();
            vec![loc.iter().map(|&(u, v)| rp(sp.x as f64 + u * cs - v * sn, sp.y as f64 + u * sn + v * cs)).collect()]
        }
        Shape::Poly { pts, r } if *r > 1 => {
            let mut pts: Vec<Pt> = pts.clone();
            pts.dedup();
            while pts.len() > 1 && pts[0] == pts[pts.len() - 1] {
                pts.pop();
            }
            if pts.len() < 3 {
                // fully rounded (inner rect of zero width): an oval or a circle
                let s2 = if pts.len() == 2 { Shape::Capsule { a: pts[0], b: pts[1], r: *r } } else { Shape::Circle { c: pts[0], r: *r } };
                return kicad_inside_rings(&s2, err);
            }
            let n = pts.len();
            let numsegs = arc_seg_count(*r, err).max(16);
            let step = 360.0 / numsegs as f64;
            let rr = *r as f64;
            let area2: i128 = (0..n).map(|i| crate::geom::poly::orient(Pt::new(0, 0), pts[i], pts[(i + 1) % n])).sum();
            let sgn = if area2 >= 0 { 1.0 } else { -1.0 };
            // outward unit normal of edge p -> q (interior on the left when area2 > 0)
            let normal = |p: Pt, q: Pt| {
                let (dx, dy) = ((q.x - p.x) as f64, (q.y - p.y) as f64);
                let l = dx.hypot(dy).max(1e-9);
                (sgn * dy / l, -sgn * dx / l)
            };
            let mut ring = Vec::new();
            for i in 0..n {
                let (p0, v, p1) = (pts[(i + n - 1) % n], pts[i], pts[(i + 1) % n]);
                let (ni, no) = (normal(p0, v), normal(v, p1));
                let (inc, out) = (sub(v, p0), sub(p1, v));
                let end = if (inc.x == 0 && out.y == 0) || (inc.y == 0 && out.x == 0) {
                    90.0
                } else {
                    (ni.0 * no.0 + ni.1 * no.1).clamp(-1.0, 1.0).acos().to_degrees()
                };
                ring.push(rp(v.x as f64 + rr * ni.0, v.y as f64 + rr * ni.1));
                if end < 1e-6 {
                    continue;
                }
                let turn = if ni.0 * no.1 - ni.1 * no.0 >= 0.0 { 1.0 } else { -1.0 };
                let mut last = end;
                while last > step {
                    last -= step;
                }
                let mut ang = if last == 0.0 { step } else { (step + last) / 2.0 };
                while ang < end {
                    let (s, c) = (turn * ang).to_radians().sin_cos();
                    ring.push(rp(v.x as f64 + rr * (ni.0 * c - ni.1 * s), v.y as f64 + rr * (ni.0 * s + ni.1 * c)));
                    ang += step;
                }
                ring.push(rp(v.x as f64 + rr * no.0, v.y as f64 + rr * no.1));
            }
            vec![ring]
        }
        Shape::Poly { pts, .. } => vec![pts.clone()],
        Shape::General { poly, .. } => poly.rings.clone(),
    }
}

/// KiCad 9 `SHAPE_LINE_CHAIN_BASE::PointInside(p, accuracy 0)`: the bare ray cast, crossing test
/// `(p1.y >= y) != (p2.y >= y)` and `x - p1.x < rescale(...)` (rounded): points on min-x and max-y edges are inside,
/// on max-x and min-y edges outside (KiCad 9 HitTest on H43 J3-21, all four edges).
fn kicad_point_inside(ring: &[Pt], q: Pt) -> bool {
    let n = ring.len();
    if n < 3 {
        return false;
    }
    let mut inside = false;
    for i in 0..n {
        let (p1, p2) = (ring[i], ring[(i + 1) % n]);
        let dy = p2.y - p1.y;
        if dy == 0 {
            continue;
        }
        let d = rescale(p2.x - p1.x, q.y - p1.y, dy);
        if ((p1.y >= q.y) != (p2.y >= q.y)) && (q.x - p1.x < d) {
            inside = !inside;
        }
    }
    inside
}

/// KiCad 9 `PAD::HitTest(pos, 0)` (the diff-pair obstacle test's "track exits the pad"): `pos` inside the pad's
/// `ERROR_INSIDE` polygon by the bare ray cast, or in its hole (`SHAPE_SEGMENT::Collide(pos, 0)`). A track end that
/// lies on a rounded corner's arc but outside its chords, or on a max-x / min-y edge, is outside (H37 PCIe_PET0_P:
/// R38's 0.15 mm corner, end 426 nm inside the arc, 2.9 µm sagitta).
fn kicad_pad_hit(b: &Board, pid: usize, q: Pt) -> bool {
    let err = kicad_max_error(b);
    let pad = &b.pads[pid];
    let mut ring_hit = false;
    let mut seen: Vec<&Shape> = Vec::new();
    for &c in &pad.cu {
        let s = &b.statics[c as usize].shape;
        if seen.contains(&s) {
            continue;
        }
        seen.push(s);
        let bb = s.bbox();
        if q.x < bb.x0 || q.x > bb.x1 || q.y < bb.y0 || q.y > bb.y1 {
            continue;
        }
        let rings = kicad_inside_rings(s, err);
        let mut ins = false;
        for ring in &rings {
            if kicad_point_inside(ring, q) {
                ins = !ins;
            }
        }
        if ins {
            ring_hit = true;
            break;
        }
    }
    if ring_hit {
        return true;
    }
    b.holes.iter().filter(|h| h.pad == pid as i32).any(|h| {
        let (core_d2, r) = match &h.shape {
            Shape::Circle { c, r } => (dot(sub(q, *c), sub(q, *c)), *r),
            Shape::Capsule { a, b: e, r } => {
                let np = nearest_point(*a, *e, q);
                (dot(sub(q, np), sub(q, np)), *r)
            }
            _ => return false,
        };
        core_d2 == 0 || (core_d2 as i128) < (r as i128) * (r as i128)
    })
}

/// `PCBR_DP_DEBUG=<tp>,<tn>`: print what blocks that coupled pair (calibration aid).
fn dbg_pair(ip: usize, inn: usize) -> bool {
    std::env::var("PCBR_DP_DEBUG").map(|v| v == format!("{},{}", ip, inn)).unwrap_or(false)
}

/// KiCad's obstacle test: anything on the layer touching the segment between the nearest points, except the two
/// parents, tracks/vias touching a coupled end point, and pads that a parent track exits.
#[allow(clippy::too_many_arguments)]
fn obstructed(chk: &Checker, ids: &[crate::index::ItemId], chord_arc: &std::collections::HashMap<crate::index::ItemId, usize>, ip: usize, inn: usize, routes: &Routes, cp: (Pt, Pt), cn: (Pt, Pt), np: Pt, nn: Pt) -> bool {
    let layer = routes.tracks[ip].layer;
    let probe = Shape::Capsule { a: nn, b: np, r: 0 };
    let bb: BBox = probe.bbox().inflate(1);
    let ends = [cn.0, cn.1, cp.0, cp.1];
    let parents = [ids[ip], ids[inn]];
    let mut rid = Vec::new();
    chk.routed.query(layer, &bb, &mut rid);
    // an arc is one KiCad item (SHAPE_ARC in the copper tree), not its chords: left out when it touches a coupled
    // end point (PCB_ARC::HitTest; H37 human MGT_RX0: the rung crossed a far chord of the N arc ending at the coupled
    // N segment), else blocking by SHAPE_ARC::Collide, which counts tangency (H13 human IO_L10_34)
    let mut seen_arcs: Vec<usize> = Vec::new();
    for id in rid {
        if parents.contains(&id) {
            continue;
        }
        if let Some(&ai) = chord_arc.get(&id) {
            if seen_arcs.contains(&ai) {
                continue;
            }
            seen_arcs.push(ai);
            let Some(arc) = arc_item(routes, ai) else { continue };
            if ends.iter().any(|&e| kicad_arc_hit(&arc, e)) {
                continue;
            }
            if kicad_arc_collide(&arc, nn, np) {
                if dbg_pair(ip, inn) {
                    eprintln!("DP T{} T{} probe {:?}-{:?} blocked by arc T{}", ip, inn, nn, np, arc.t0);
                }
                return true;
            }
            continue;
        }
        let Some(it) = chk.routed.get(id) else { continue };
        let s = it.shape();
        if dbg_pair(ip, inn) {
            eprintln!("DP T{} T{} probe {:?}-{:?} candidate {:?} net {} {:?} touches_end {}", ip, inn, nn, np, id, it.net, s, ends.iter().any(|&e| shapes_touch(&Shape::Circle { c: e, r: 0 }, &s)));
        }
        if ends.iter().any(|&e| shapes_touch(&Shape::Circle { c: e, r: 0 }, &s)) {
            continue;
        }
        // the copper tree holds a via's effective shape on the layer: its hole where it is not flashed
        let s = match it.geom {
            RoutedGeom::Via { .. } if chk.via_flash(id) & crate::board::layer_bit(layer) == 0 => it.drill_shape().unwrap_or(s),
            _ => s,
        };
        if kicad_collide0(&probe, &s) {
            if dbg_pair(ip, inn) {
                eprintln!("DP T{} T{} probe {:?}-{:?} blocked by routed {:?} {:?}", ip, inn, nn, np, id, s);
            }
            return true;
        }
    }
    let mut sid = Vec::new();
    chk.stat.query(layer, &bb, &mut sid);
    let tp = &routes.tracks[ip];
    let tn = &routes.tracks[inn];
    for s in sid {
        let st = &chk.board.statics[s as usize];
        match st.kind {
            // the DRC copper item tree (drc_cache_generator) holds tracks, vias, pads, graphics and text, not zones
            crate::board::StaticKind::Copper { owner: crate::board::CuOwner::Zone(_), .. } => continue,
            crate::board::StaticKind::Copper { owner, .. } => {
                if let crate::board::CuOwner::Pad(pid) = owner {
                    let inside = |q: Pt| kicad_pad_hit(&chk.board, pid as usize, q);
                    if (inside(tp.a) ^ inside(tp.b)) || (inside(tn.a) ^ inside(tn.b)) {
                        continue;
                    }
                }
                if kicad_collide0(&probe, &st.shape) {
                    if dbg_pair(ip, inn) {
                        eprintln!("DP T{} T{} probe {:?}-{:?} blocked by static {} {:?}", ip, inn, nn, np, s, st.shape);
                    }
                    return true;
                }
            }
            _ => continue,
        }
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rr(x0: i64, y0: i64, x1: i64, y1: i64, r: i64) -> Shape {
        Shape::Poly { pts: vec![Pt::new(x0, y0), Pt::new(x1, y0), Pt::new(x1, y1), Pt::new(x0, y1)], r }
    }

    fn hit(s: &Shape, x: i64, y: i64) -> bool {
        kicad_inside_rings(s, 5000).iter().filter(|g| kicad_point_inside(g, Pt::new(x, y))).count() % 2 == 1
    }

    /// KiCad 9 `PAD::HitTest(p, 0)` as measured with KiCad's python on the two pads of the H37 / H43 cases.
    #[test]
    fn pad_hit_test_matches_kicad() {
        // H43 J3-21: 1.2 x 0.3 mm round rect (90 deg), corner radius 75 um: edges max-y and min-x in, min-y and max-x out
        let j3 = rr(81_385_000, 104_175_000, 82_435_000, 104_325_000, 75_000);
        assert!(hit(&j3, 82_060_000, 104_400_000));
        assert!(!hit(&j3, 82_060_000, 104_100_000));
        assert!(hit(&j3, 81_310_000, 104_250_000));
        assert!(!hit(&j3, 82_510_000, 104_250_000));
        assert!(hit(&j3, 82_060_000, 104_399_999));
        assert!(hit(&j3, 82_060_000, 104_300_000));
        // H37 R38-2: 0.6 mm square, corner radius 150 um (KiCad's polygon: 20 vertices); the end 426 nm inside the
        // corner arc is outside the chords
        let r38 = rr(167_826_095, 128_553_610, 168_126_095, 128_853_610, 150_000);
        assert_eq!(kicad_inside_rings(&r38, 5000)[0].len(), 20);
        assert!(!hit(&r38, 168_192_200, 128_987_783));
        assert!(hit(&r38, 167_976_095, 128_703_610));
        // the same corner vertex KiCad prints: (168264677, 128911013) on the 22.5 deg chord
        assert!(kicad_inside_rings(&r38, 5000)[0].contains(&Pt::new(168_264_677, 128_911_013)));
    }

    /// The obstacle probe: a via exactly tangent does not collide (H19 SYZYGY1.D0), a rect touching it does.
    #[test]
    fn probe_collision_strict_for_round_shapes() {
        let probe = Shape::Capsule { a: Pt::new(131_100_000, 98_300_000), b: Pt::new(130_300_000, 98_300_000), r: 0 };
        let via = Shape::Circle { c: Pt::new(130_700_000, 98_100_000), r: 200_000 };
        assert!(!kicad_collide0(&probe, &via));
        let via2 = Shape::Circle { c: Pt::new(130_700_000, 98_100_001), r: 200_000 };
        assert!(kicad_collide0(&probe, &via2));
        let rect = rr(130_600_000, 98_000_000, 130_800_000, 98_300_000, 0);
        assert!(kicad_collide0(&probe, &rect));
    }

    /// Arcs: tangency collides (H13 human IO_L10_34: KiCad drops the coupled pair behind a tangent P arc).
    #[test]
    fn arc_collision_inclusive() {
        let arc = ArcItem { t0: 0, a: Pt::new(153_170_000, 114_987_000), m: Pt::new(153_206_770, 115_002_230), b: Pt::new(153_222_000, 115_039_000), layer: 0, width: 104_000 };
        assert!(kicad_arc_collide(&arc, Pt::new(153_274_000, 114_633_000), Pt::new(153_274_000, 115_091_000)));
        assert!(!kicad_arc_collide(&arc, Pt::new(153_275_000, 114_633_000), Pt::new(153_275_000, 115_091_000)));
        let next = ArcItem { t0: 0, a: Pt::new(153_222_000, 115_039_000), m: Pt::new(153_237_230, 115_075_770), b: Pt::new(153_274_000, 115_091_000), layer: 0, width: 104_000 };
        assert_eq!(kicad_arc_dist(&next, Pt::new(153_274_000, 115_091_000)), 0);
    }

    /// The FORMAT.md tiny board, R2.1 on "*.Cu" (layers F|B, copper on both) with its F.Cu copper moved to x0..x0+1 mm.
    fn tiny_star_cu(x0: i64) -> Board {
        let t = include_str!("../../examples/tiny/board.pcbr")
            .replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 8000000 4000000 smd 0,1")
            .replace(
                "CU P 1 0 1 200000 250000 P 0 4 7500000 3700000 8500000 3700000 8500000 4300000 7500000 4300000",
                &format!(
                    "CU P 1 0 1 200000 250000 P 0 4 {a} 3700000 {b} 3700000 {b} 4300000 {a} 4300000\nCU P 1 1 1 200000 250000 P 0 4 7500000 3700000 8500000 3700000 8500000 4300000 7500000 4300000",
                    a = x0,
                    b = x0 + 1_000_000
                ),
            );
        Board::parse(&t).unwrap()
    }
    fn graph_edges(b: &Board, tracks: Vec<crate::routes::Track>) -> Vec<Vec<usize>> {
        let mut r = Routes::new(b.hash, "test");
        r.tracks = tracks;
        let arc_of = vec![None; r.tracks.len()];
        net_graph(b, &r, &[], 1, &arc_of).adj
    }

    /// D's two KiCad connectivity rules in the CN graph (items: tracks, then pads R1.1, R2.1).
    /// PW-679 0551 J10.2 / J10.3 (smd, "*.Cu"): a B.Cu track ending inside the pad is not connected to it in KiCad;
    /// 0407 / 0643 / 0674: tangent pads are not joined.
    #[test]
    fn cn_graph_star_cu_pad_and_tangent_pads() {
        // a track from y 5.5 mm ending on R2.1's centre
        let b = tiny_star_cu(7_500_000);
        let onto = |layer| crate::routes::Track { net: 1, layer, pid: 0, width: 200_000, flags: "-".into(), a: Pt::new(8_000_000, 5_500_000), b: Pt::new(8_000_000, 4_000_000) };
        assert!(!graph_edges(&b, vec![onto(1)])[0].contains(&2), "B.Cu track joined a *.Cu SMD pad");
        assert!(graph_edges(&b, vec![onto(0)])[0].contains(&2));
        // R2.1's F.Cu copper tangent to R1.1's right edge (x 2.5 mm): two groups; 2 um of overlap: one
        // (no tracks: items R1.1 = 0, R2.1 = 1)
        assert!(!graph_edges(&tiny_star_cu(2_500_000), vec![])[0].contains(&1));
        assert!(graph_edges(&tiny_star_cu(2_498_000), vec![])[0].contains(&1));
    }

    /// `pad_components` (pair.rs (b)): two stacked pads of one net, F.Cu and B.Cu at the same xy (H37 C39.2 over
    /// C37.2), are apart until a via joins them.
    #[test]
    fn pad_components_stacked_pads_and_via() {
        let t = include_str!("../../examples/tiny/board.pcbr")
            .replace("FP 1 R2 8000000 4000000 0 F 0", "FP 1 R2 2000000 4000000 0 B 0")
            .replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 2000000 4000000 smd 1")
            .replace(
                "CU P 1 0 1 200000 250000 P 0 4 7500000 3700000 8500000 3700000 8500000 4300000 7500000 4300000",
                "CU P 1 1 1 200000 250000 P 0 4 1500000 3700000 2500000 3700000 2500000 4300000 1500000 4300000",
            );
        let b = Board::parse(&t).unwrap();
        let mut r = Routes::new(b.hash, "test");
        let c = pad_components(&b, &r, 1);
        assert_ne!(c[0], c[1], "stacked pads on F.Cu and B.Cu joined without a via");
        r.vias.push(crate::routes::Via { net: 1, span: 0, p: Pt::new(2_000_000, 4_000_000), dia: 600_000, drill: 300_000, flags: "-".into() });
        let c = pad_components(&b, &r, 1);
        assert_eq!(c[0], c[1], "a via in both pads does not join them");
    }
}
