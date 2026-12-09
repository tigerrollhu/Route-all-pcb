//! PE1, pair escapes from the balls (ball mode, PCBR_PAIR_ESC=ball). Specification: design\PAIR_ESC_DECISION.md with
//! CROSS_PAIR_ESC_A_on_B.md §3 (M1–M7), REVIEW_PAIR_ESC_B.md §2.2–2.3 and FINAL_PAIR_ESC_A.md (M8–M10). Child module
//! of `pair` (`#[path = "pair_esc.rs"] mod esc;`); it uses `PairRouter`'s private fields. Nothing here runs outside
//! ball mode (`PairRouter::pe` is None there).
//!
//! An array end of a connection (`Term::arr`) is escaped by `escape_end` where the class pair from the balls fails,
//! or is not tried because the shallower ball is deeper than ring 1. The escape runs inside the array's region with
//! the region job (M1: per layer the class's neck profile in S0's region `array:<ref>` when S0 wrote one, else the
//! class profile; the gap by G1's floor) to an exit (`exits`): a lattice node 0.2–0.5 mm inside the exit region's
//! edge (the ball cells grown by 0.5 mm, or S0's region where it is larger: `Arr::region`),
//! heading out, from which the trunk leaves straight at class geometry (`Term::dir`, a zero-leg port). Where the
//! region job is not the class job the exit's inward port carries the taper (two 45° legs).
//! Ladder by depth (M10): rings 0–1 E1 then E2; deeper E2 then E1.
//! - E1: on the ball layer, from the balls to an exit there; one search per side of P, no via moves, pop cap
//!   `ESC_POPS`, the search window the region.
//! - E2: from a via pair at interstice sites of the two balls (stubs on the ball layer, `dogbone_try` with the region
//!   job; the best `ESC_SITE_PAIRS` site pairs of the first span that has any, fewest layers first) to exits on the
//!   span's other layers.
//! A candidate (one per search side) is emitted with the region profiles and kept only if
//! - M4: the end's own copper has no coupling outside the gap window (`length::diff_pair`);
//! - its uncoupled length is at most max(1 mm, (0.9 U_max − 1 mm) / the pair's array ends);
//! - the site filter (PCBR_PAIR_ESC_SITES, default on; 0 = the measurement arm): on a grid array every netted ball
//!   deeper than the outer row with no copper on its pad still matches a distinct free via site. Sites are the
//!   interstice centres; a site is free for a ball when a via of its net on the through span is legal there at the
//!   start and no pair copper comes closer to it than the ball's via radius plus clearance (its class's VIARULE row).
//!   Staggered and irregular ball fields have no site model.
//! The cheapest kept candidate wins: search cost (+ the longer stub for E2) + one ball step d_nn per site it closes
//! (M8).
//! Reasons (PAIR cfail of the first end that failed, `esc:<reason>`): noexit, taper, nosite, nopath, pops, gap, cap,
//! site.
use super::*;
use crate::board::PadAttr;

/// pop cap of one escape search
const ESC_POPS: usize = 40_000;
/// exits kept per layer, and per region side
const ESC_EXITS: usize = 12;
const ESC_EXITS_SIDE: usize = 6;
/// E2: via site pairs kept per span
const ESC_SITE_PAIRS: usize = 3;
/// the exit band: lattice nodes this far inside the region edge (nm)
const BAND_IN: i64 = 200_000;
const BAND_OUT: i64 = 500_000;
/// M5: an exit of a narrower region job whose terminals are farther apart than this is rejected (nm)
const TAPER_MAX: f64 = 480_000.0;
/// the exit region: the ball cells (pad centres ± d_nn / 2) grown by this, at least (nm; the review's S0 margin)
const REGION_GROW: i64 = 500_000;
/// E2: the stub limit (nm), as M1's dogbone
const STUB_MAX: f64 = 1_500_000.0;
/// SPLIT: candidates tried per end, and row 30's neck balance less 0.05 mm (nm)
const ESC_SPLIT_CANDS: usize = 6;
const SPLIT_NECK_BAL: f64 = 450_000.0;
/// SPLIT and GATE, row 30 as the judge's pair_neck_mismatch: each neck-to-class transition of a member needs one of
/// its partner's within this distance (nm). The judge's own value, FAB_PAIR_NECK_TOL_NM (py\ingest.py, its one
/// definition), mirrored here because board.pcbr does not carry it
const PNM_TOL: i64 = 500_000;
const NONE: usize = usize::MAX;

/// A ball that needs a via site (site filter): its net, its adjacent free sites, still to be served
pub(super) struct Need {
    net: NetId,
    sites: Vec<usize>,
    live: bool,
}

/// One pin array (an `array_fps` footprint) in ball mode.
pub(super) struct Arr {
    pub fp: u32,
    /// pad-centre box
    pub pbox: BBox,
    /// M2: median distance from a pad to its nearest other pad (the ball step)
    pub dnn: i64,
    /// the exit region: the ball cells grown by REGION_GROW, joined with S0's `array:<ref>` region's box
    pub region: BBox,
    /// a regular grid on the axes (the site model holds)
    pub grid: bool,
    /// the array's pads (for E2's clearance rule)
    pads: Vec<PadId>,
    sites: Vec<Pt>,
    /// per site: pair copper closer than this closes it (the largest via radius + clearance of its balls)
    srad: Vec<i64>,
    closed: Vec<bool>,
    need: Vec<Need>,
    mate_s: Vec<usize>,
    mate_b: Vec<usize>,
}

impl Arr {
    /// Ring depth of a ball: its smallest distance to the edges of the pad-centre box in ball steps (M2)
    pub fn depth(&self, p: Pt) -> i64 {
        let m = (p.x - self.pbox.x0).min(self.pbox.x1 - p.x).min(p.y - self.pbox.y0).min(self.pbox.y1 - p.y).max(0);
        (m as f64 / self.dnn.max(1) as f64).round() as i64
    }
}

/// Ball-mode state of the pair router.
pub(super) struct Pe {
    pub arrs: Vec<Arr>,
    pub by_fp: HashMap<u32, usize>,
    /// PCBR_PAIR_ESC_SITES (default on)
    sites_on: bool,
    /// the pair being routed: its balls need no site
    pub cur: (NetId, NetId),
    /// balls dropped from the site model when a kept pair's copper outside the filter (trunks, class pairs from the
    /// balls) closed their last site
    pub lost: usize,
    /// balls the site model serves at the start
    pub served0: usize,
}

fn seg_dist(p: Pt, a: Pt, b: Pt) -> f64 {
    let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
    let l2 = dx * dx + dy * dy;
    let t = if l2 <= 0.0 { 0.0 } else { (((p.x - a.x) as f64 * dx + (p.y - a.y) as f64 * dy) / l2).clamp(0.0, 1.0) };
    let (qx, qy) = (a.x as f64 + t * dx, a.y as f64 + t * dy);
    ((p.x as f64 - qx).powi(2) + (p.y as f64 - qy).powi(2)).sqrt()
}

/// Kuhn's augmenting path for ball `b` over sites not closed and not in `extra`; balls for which `free` holds give
/// their site up.
fn augment(need: &[Need], closed: &[bool], extra: &HashSet<usize>, mate_s: &mut [usize], mate_b: &mut [usize], free: &dyn Fn(usize) -> bool, b: usize, seen: &mut [bool]) -> bool {
    for &s in &need[b].sites {
        if closed[s] || seen[s] || extra.contains(&s) {
            continue;
        }
        seen[s] = true;
        let o = mate_s[s];
        let take = o == NONE || free(o) || augment(need, closed, extra, mate_s, mate_b, free, o, seen);
        if take {
            if o != NONE && mate_b[o] == s {
                mate_b[o] = NONE;
            }
            mate_s[s] = b;
            mate_b[b] = s;
            return true;
        }
    }
    false
}

/// `PCBR_PAIR_ESC_XSITE`: 0 off, 1 exact E2 sites, 2 the labelled arm `near`.
pub(super) fn xsite_mode() -> u8 {
    match std::env::var("PCBR_PAIR_ESC_XSITE").as_deref() {
        Ok("1") => 1,
        Ok("near") => 2,
        _ => 0,
    }
}

/// XSITE (design\ITEM12_DECISION.md step 1): the site offered for `ball` (net `net`, span `span`) at interstice
/// centre `s`, with its tag.
/// - Tag 0: `s` itself, where the padstack in use there (VIAMIN or the class via) is legal.
/// - Otherwise the nearest legal point on the segment from `s` toward the ball, in 5 um steps. Tag 1 when its land's
///   edge is at least the mask web from the ball's own copper (`RULE mask_min_web`, or 0.1 mm where the board sets
///   0). Tag 2 when it is closer, offered only with `mode` 2 (`near`).
/// - None: no legal point before the land touches its own ball (a via in pad), or a tag-2 point with `mode` 1.
fn xsite_at(chk: &Checker, ball: PadId, net: NetId, span: SpanId, s: Pt, mode: u8) -> Option<(Pt, u8)> {
    let b = &chk.board;
    let c = b.pads[ball as usize].pos;
    let cls = b.nets[net as usize].cls;
    let web = if b.rules.mask_min_web > 0 { b.rules.mask_min_web } else { 100_000 };
    let own: Vec<Shape> = b.pads[ball as usize].cu.iter().map(|&sid| b.statics[sid as usize].shape.clone()).collect();
    // the land radius of the padstack in use at q, and that radius when the via is legal there
    let land_r = |q: Pt| -> Option<i64> { b.via_min(cls, span, q).map(|x| x.0).or_else(|| b.via_rule(cls, span, q).map(|v| v.dia)).map(|d| (d + 1) / 2) };
    let legal = |q: Pt| -> Option<i64> {
        let r = land_r(q)?;
        let ok = match b.via_min(cls, span, q) {
            Some((dia, drill)) => chk.legal_via_pad(span, q, net, dia, drill).is_empty(),
            None => chk.legal_via(0, span, q, net).is_empty(),
        };
        ok.then_some(r)
    };
    if legal(s).is_some() {
        return Some((s, 0));
    }
    let l = dlen(s, c);
    let mut t = 5_000.0;
    while t < l {
        let q = Pt::new(s.x + ((c.x - s.x) as f64 * t / l).round() as i64, s.y + ((c.y - s.y) as f64 * t / l).round() as i64);
        if let Some(rl) = legal(q) {
            let land = Shape::Circle { c: q, r: rl };
            let tag = if own.iter().all(|o| shape_ge(&land, o, web)) { 1 } else { 2 };
            return (tag == 1 || mode == 2).then_some((q, tag));
        }
        // a land touching its own ball is a via in pad: no point nearer the ball is legal
        let rl = land_r(q)?;
        if own.iter().any(|o| shapes_touch(&Shape::Circle { c: q, r: rl }, o)) {
            return None;
        }
        t += 5_000.0;
    }
    None
}

/// The ball-mode arrays of the board (array_fps's footprints, in footprint order).
pub(super) fn build(chk: &Checker, fps: &HashMap<u32, BBox>) -> Pe {
    let b = &chk.board;
    let sites_on = !std::env::var("PCBR_PAIR_ESC_SITES").is_ok_and(|s| s == "0");
    // XSITE: the site model offers a ball the sites E2 offers it (`xsite_at`), shifted ones included
    let xsite = xsite_mode();
    let mut keys: Vec<u32> = fps.keys().copied().collect();
    keys.sort_unstable();
    let mut per: HashMap<u32, Vec<PadId>> = HashMap::new();
    for (i, pd) in b.pads.iter().enumerate() {
        if pd.attr == PadAttr::Smd && fps.contains_key(&pd.fp) {
            per.entry(pd.fp).or_default().push(i as PadId);
        }
    }
    // the through span: the most layers
    let through = (0..b.spans.len() as SpanId).max_by_key(|&s| (b.spans[s as usize].layers().count_ones(), Reverse(s)));
    let mut arrs = Vec::new();
    let mut by_fp = HashMap::new();
    let mut served0 = 0;
    for fp in keys {
        let pads = per.remove(&fp).unwrap_or_default();
        let pts: Vec<Pt> = pads.iter().map(|&q| b.pads[q as usize].pos).collect();
        if pts.len() < 2 {
            continue;
        }
        let mut pbox = BBox::EMPTY;
        for &p in &pts {
            pbox.add_pt(p);
        }
        let mut nn: Vec<i64> = pts.iter().enumerate().map(|(i, a)| pts.iter().enumerate().filter(|&(j, _)| j != i).map(|(_, q)| dlen(*a, *q)).fold(f64::MAX, f64::min) as i64).collect();
        nn.sort_unstable();
        let dnn = nn[nn.len() / 2].max(1);
        // a regular grid on the axes: array_fps's pitches, at least 9 pads with all four axis neighbours
        let mut xs: Vec<i64> = pts.iter().map(|p| p.x).collect();
        let mut ys: Vec<i64> = pts.iter().map(|p| p.y).collect();
        xs.sort_unstable();
        xs.dedup();
        ys.sort_unstable();
        ys.dedup();
        let pitch = |v: &[i64]| v.windows(2).map(|w| w[1] - w[0]).filter(|&d| d > 1000).min().unwrap_or(0);
        let (px, py) = (pitch(&xs), pitch(&ys));
        let near = |a: Pt, dx: i64, dy: i64| pts.iter().any(|q| (q.x - a.x - dx).abs() <= px / 4 && (q.y - a.y - dy).abs() <= py / 4);
        let grid = px > 0 && py > 0 && pts.iter().filter(|&&a| near(a, px, 0) && near(a, -px, 0) && near(a, 0, py) && near(a, 0, -py)).count() >= 9;
        // the exit region: the ball cells (pad centres ± d_nn / 2) grown by REGION_GROW, and S0's `array:<ref>`
        // region where it is larger. REVIEW_PAIR_ESC_B.md §2.2 puts the exit band 0.2–0.5 mm inside S0's region on
        // the premise that S0's margin is 0.5 mm, so that the band lies outside the ball box; S0 writes the ball
        // cells themselves (H37 U18: pad centres ± 0.4 mm), and a band inside them lies on the outer balls. A width
        // neck stays inside S0's region regardless: its profile is illegal outside it, so an exit whose taper would
        // leave the region has no legal inward port.
        let g = dnn / 2 + REGION_GROW;
        let mut region = BBox { x0: pbox.x0 - g, y0: pbox.y0 - g, x1: pbox.x1 + g, y1: pbox.y1 + g };
        let rname = format!("array:{}", b.fps[fp as usize].reference);
        if let Some(r) = b.regions.iter().find(|r| r.name == rname) {
            for x in &r.bboxes {
                region.add_pt(Pt::new(x.x0, x.y0));
                region.add_pt(Pt::new(x.x1, x.y1));
            }
        }
        let mut a = Arr { fp, pbox, dnn, region, grid, pads: pads.clone(), sites: Vec::new(), srad: Vec::new(), closed: Vec::new(), need: Vec::new(), mate_s: Vec::new(), mate_b: Vec::new() };
        if grid {
            if let Some(ts) = through {
                // interstice centres inside the pad-centre box
                let mut at: HashMap<(i64, i64), usize> = HashMap::new();
                let key = |p: Pt| ((p.x + 5_000).div_euclid(10_000), (p.y + 5_000).div_euclid(10_000));
                for &p in &pts {
                    for (sx, sy) in [(1, 1), (1, -1), (-1, 1), (-1, -1)] {
                        let s = Pt::new(p.x + sx * px / 2, p.y + sy * py / 2);
                        if s.x <= pbox.x0 || s.x >= pbox.x1 || s.y <= pbox.y0 || s.y >= pbox.y1 {
                            continue;
                        }
                        if let std::collections::hash_map::Entry::Vacant(e) = at.entry(key(s)) {
                            e.insert(a.sites.len());
                            a.sites.push(s);
                        }
                    }
                }
                a.srad = vec![0; a.sites.len()];
                a.closed = vec![false; a.sites.len()];
                a.mate_s = vec![NONE; a.sites.len()];
                // balls that need a site: a net, deeper than the outer row, a via of their class on the through span
                for &q in &pads {
                    let pd = &b.pads[q as usize];
                    if pd.net == 0 || b.nets[pd.net as usize].kind == 'X' || b.is_free_pad(q) || a.depth(pd.pos) < 1 {
                        continue;
                    }
                    let Some(vr) = chk.via_rule(pd.net, ts, pd.pos) else { continue };
                    let rc = (vr.dia + 1) / 2 + vr.clr;
                    let mut ss = Vec::new();
                    for (sx, sy) in [(1, 1), (1, -1), (-1, 1), (-1, -1)] {
                        let s = Pt::new(pd.pos.x + sx * px / 2, pd.pos.y + sy * py / 2);
                        if let Some(&si) = at.get(&key(s)) {
                            let ok = if xsite > 0 { xsite_at(chk, q, pd.net, ts, a.sites[si], xsite).is_some() } else { chk.legal_via(0, ts, a.sites[si], pd.net).is_empty() };
                            if ok {
                                ss.push(si);
                                a.srad[si] = a.srad[si].max(rc);
                            }
                        }
                    }
                    a.need.push(Need { net: pd.net, sites: ss, live: true });
                }
                a.mate_b = vec![NONE; a.need.len()];
                let none = HashSet::new();
                for bi in 0..a.need.len() {
                    let mut seen = vec![false; a.sites.len()];
                    let ok = augment(&a.need, &a.closed, &none, &mut a.mate_s, &mut a.mate_b, &|_: usize| false, bi, &mut seen);
                    // a ball with no site at the start is not the pairs' to keep
                    a.need[bi].live = ok;
                    served0 += ok as usize;
                }
            }
        }
        by_fp.insert(fp, arrs.len());
        arrs.push(a);
    }
    Pe { arrs, by_fp, sites_on, cur: (0, 0), lost: 0, served0 }
}

/// One exit: the trunk's terminals (class offsets, `dir` set) and the escape's target port (inward, region job).
struct Exit {
    tp: Term,
    tn: Term,
    port: Port,
}

/// A kept escape candidate.
struct Cand {
    rank: f64,
    tp: Term,
    tn: Term,
    pieces: Pieces,
    vias: PVias,
    /// SPLIT: the profile of each stub segment (empty for E1 and E2, whose segments take the region job's)
    spid: Vec<((NetId, LayerId, Pt, Pt), ProfId)>,
}

impl PairRouter<'_> {
    /// M1: the job inside the region of array `ai`: per layer S0's neck profiles of the two classes when S0 wrote
    /// them for `array:<ref>`, else the class profiles; the gap by G1's floor (the window's minimum + 2 µm when it is
    /// below opt, else opt), at least the profiles' and the classes' P–N clearance, inside the window.
    pub(super) fn region_job(&self, job: &PairJob, ai: usize) -> PairJob {
        let b = &self.chk.board;
        let rf = &b.fps[self.pe.as_ref().unwrap().arrs[ai].fp as usize].reference;
        let (cp, cn) = (b.nets[job.p as usize].cls, b.nets[job.n as usize].cls);
        let mut geo = job.geo.clone();
        for (l, slot) in geo.iter_mut().enumerate() {
            let Some(g) = job.geo[l] else { continue };
            let lid = l as LayerId;
            let pp = b.array_neck(cp, lid, rf).unwrap_or(g.pid_p);
            let pn = b.array_neck(cn, lid, rf).unwrap_or(g.pid_n);
            let (lo, opt, hi) = job.rules.gap[l];
            let pf = &b.profiles;
            let clr = pf[pp as usize].clr.max(pf[pn as usize].clr).max(b.pair_clearance(cp, cn, lid));
            let floor = match (lo, opt) {
                (Some(m), Some(o)) if m < o => m + 2_000,
                (_, Some(o)) => o,
                (Some(m), None) => m + 2_000,
                _ => g.gap,
            };
            let mut gap = floor.max(clr);
            if let Some(m) = lo {
                gap = gap.max(m + 2_000);
            }
            if let Some(m) = hi {
                gap = gap.min(m - 2_000);
            }
            let (wp, wn) = (pf[pp as usize].width, pf[pn as usize].width);
            let s = gap + (wp + wn) / 2;
            let hp = s / 2;
            *slot = Some(Geo { pid_p: pp, pid_n: pn, wp, wn, gap, hp, hn: s - hp, gmin: lo, gmax: hi });
        }
        PairJob { geo, geo_h: None, ..job.clone() }
    }

    /// The array index and ring depth (of the shallower ball) of a connection end, if it is an array end.
    pub(super) fn arr_end(&self, a: &Term, b: &Term) -> Option<(usize, i64)> {
        let pe = self.pe.as_ref()?;
        let ai = a.arr.or(b.arr)? as usize;
        let ar = &pe.arrs[ai];
        Some((ai, ar.depth(a.pt).min(ar.depth(b.pt))))
    }

    /// The zero-leg port of an exit terminal pair (`Term::dir`): the trunk leaves straight at class geometry.
    pub(super) fn dir_port(&mut self, job: &PairJob, tp: &Term, tn: &Term) -> Option<Port> {
        let (d, sigma) = tp.dir?;
        let l = tp.layers.trailing_zeros() as LayerId;
        let g = job.geo[l as usize]?;
        let c = sub(tp.pt, offv(d, g.hp, sigma));
        let (ix, iy) = (self.lat.floor_ix(c.x), self.lat.floor_iy(c.y));
        if !self.lat.valid(ix, iy) {
            return None;
        }
        let node = self.lat.node(l, ix as u32, iy as u32);
        if self.lat.node_pos(node) != c || !self.run_ok(job, node, d, sigma) {
            return None;
        }
        let alts = if self.p2 { vec![(vec![tp.pt], vec![tn.pt], 0.0, 0.0)] } else { Vec::new() };
        Some(Port { node, d, sigma, leg_p: vec![tp.pt], leg_n: vec![tn.pt], u: 0.0, skew: 0.0, score: 0.0, alts, vt: 0, g0: 0.0 })
    }

    /// Exits of array `ai` on layer `l` (REVIEW_PAIR_ESC_B.md §2.2 "Exit terminals"): lattice nodes c 0.2–0.5 mm inside
    /// the region edge, one per two lattice pitches along it, heading out; terminals c ± the class offsets. Kept when
    /// the class run outward is legal and the region job has an inward port there (its legs are the taper), ranked by
    /// |mid − c| + |c − far|, the best ESC_EXITS, at most ESC_EXITS_SIDE per side. Second value: exits refused by M5.
    fn exits(&mut self, job: &PairJob, jn: &PairJob, ai: usize, l: LayerId, mid: Pt, far: Pt) -> (Vec<Exit>, usize) {
        let (Some(g), Some(gn)) = (job.geo[l as usize], jn.geo[l as usize]) else { return (Vec::new(), 0) };
        let r = self.pe.as_ref().unwrap().arrs[ai].region;
        let p = self.lat.pitch;
        let mut cand: Vec<(f64, Pt, usize)> = Vec::new();
        // the lattice line nearest the edge with at least BAND_IN to it, if within BAND_OUT
        let xin1 = self.lat.origin.x + self.lat.floor_ix(r.x1 - BAND_IN) * p;
        let xin0 = self.lat.origin.x + (self.lat.floor_ix(r.x0 + BAND_IN - 1) + 1) * p;
        let yin1 = self.lat.origin.y + self.lat.floor_iy(r.y1 - BAND_IN) * p;
        let yin0 = self.lat.origin.y + (self.lat.floor_iy(r.y0 + BAND_IN - 1) + 1) * p;
        let score = |c: Pt| dlen(mid, c) + dlen(c, far);
        for (d, fixed, lo, hi, vertical) in [(0usize, xin1, yin0, yin1, true), (4, xin0, yin0, yin1, true), (2, yin1, xin0, xin1, false), (6, yin0, xin0, xin1, false)] {
            let depth = match d {
                0 => r.x1 - fixed,
                4 => fixed - r.x0,
                2 => r.y1 - fixed,
                _ => fixed - r.y0,
            };
            if !(BAND_IN..=BAND_OUT).contains(&depth) || hi < lo {
                continue;
            }
            let mut t = lo;
            while t <= hi {
                let c = if vertical { Pt::new(fixed, t) } else { Pt::new(t, fixed) };
                cand.push((score(c), c, d));
                t += 2 * p;
            }
        }
        cand.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
        let narrower = gn.wp < g.wp || gn.wn < g.wn;
        let same = gn.pid_p == g.pid_p && gn.pid_n == g.pid_n && gn.gap == g.gap;
        // inward steps from c to the inward port's run start: the 45° taper legs need as much along as across
        let dh = (g.hp - gn.hp).abs().max((g.hn - gn.hn).abs());
        let kin = if same { 0 } else { (dh + p - 1) / p + 1 };
        let mut out: Vec<Exit> = Vec::new();
        let mut per_side = [0usize; 8];
        let mut taper = 0;
        let mut kept = 0;
        // PCBR_PAIR_DEBUG: candidates off the lattice, trunk run refused, inward port refused (per side of P)
        let mut nd = [0usize; 3];
        let pd0 = self.pdbg;
        for &(_, c, d) in &cand {
            if kept >= ESC_EXITS {
                break;
            }
            if per_side[d] >= ESC_EXITS_SIDE {
                continue;
            }
            let (ix, iy) = (self.lat.floor_ix(c.x), self.lat.floor_iy(c.y));
            if !self.lat.valid(ix, iy) {
                nd[0] += 1;
                continue;
            }
            let node = self.lat.node(l, ix as u32, iy as u32);
            let din = (d + 4) % 8;
            let mut any = false;
            for sigma in [1i64, -1] {
                let xp = add(c, offv(d, g.hp, sigma));
                let xn = add(c, offv(d, g.hn, -sigma));
                if narrower && dlen(xp, xn) > TAPER_MAX {
                    taper += 1;
                    continue;
                }
                // the trunk's first run move, class geometry (not cached: the caches hold the region job now)
                if !self.run_ok_eval(job, node, d, sigma) {
                    nd[1] += 1;
                    continue;
                }
                let tp = Term { pt: xp, layers: layer_bit(l), pad: None, arr: None, dir: Some((d, sigma)) };
                let tn = Term { pt: xn, layers: layer_bit(l), pad: None, arr: None, dir: Some((d, sigma)) };
                let port = if same {
                    if !self.run_ok(jn, node, din, -sigma) {
                        nd[2] += 1;
                        continue;
                    }
                    Port { node, d: din, sigma: -sigma, leg_p: vec![xp], leg_n: vec![xn], u: 0.0, skew: 0.0, score: 0.0, alts: Vec::new(), vt: 0, g0: 0.0 }
                } else {
                    let m = add(c, mul(dv(din), kin * p));
                    let (mx, my) = (self.lat.floor_ix(m.x), self.lat.floor_iy(m.y));
                    if !self.lat.valid(mx, my) {
                        continue;
                    }
                    let mn = self.lat.node(l, mx as u32, my as u32);
                    let Some(pt) = self.port_at(&tp, &tn, jn, l, mn, din, -sigma, &gn, f64::MAX) else {
                        nd[2] += 1;
                        continue;
                    };
                    pt
                };
                let mut port = port;
                if self.p2 && port.alts.is_empty() {
                    port.alts.push((port.leg_p.clone(), port.leg_n.clone(), port.u, port.skew));
                }
                out.push(Exit { tp, tn, port });
                any = true;
            }
            if any {
                per_side[d] += 1;
                kept += 1;
            }
        }
        if self.dbg {
            eprintln!(
                "  exits L{}: {} candidates, same job {}, kin {}, class gap {} region gap {}; off lattice {}, trunk run refused {}, inward port refused {} (port_at: run {}, P legs {}, N legs {})",
                l,
                cand.len(),
                same,
                kin,
                g.gap,
                gn.gap,
                nd[0],
                nd[1],
                nd[2],
                self.pdbg[0] - pd0[0],
                self.pdbg[1] - pd0[1],
                self.pdbg[2] - pd0[2]
            );
        }
        (out, taper)
    }

    /// E2 via sites of a ball (REVIEW_PAIR_ESC_B.md §2.2 E2): lattice nodes within 0.8 ball step of it whose distance
    /// to the nearest other pad centre of the array is at least 0.9 × the largest such distance, the best per octant
    /// around the ball; the pad centre too when FP `vip` is set.
    fn via_sites(&self, ai: usize, ball: PadId) -> Vec<Pt> {
        let b = &self.chk.board;
        let ar = &self.pe.as_ref().unwrap().arrs[ai];
        let c = b.pads[ball as usize].pos;
        let r = 0.8 * ar.dnn as f64;
        let others: Vec<Pt> = ar.pads.iter().filter(|&&q| q != ball).map(|&q| b.pads[q as usize].pos).filter(|&q| dlen(q, c) <= 2.0 * ar.dnn as f64 + r).collect();
        let p = self.lat.pitch;
        let ri = (r as i64) / p + 1;
        let (cx, cy) = (self.lat.floor_ix(c.x), self.lat.floor_iy(c.y));
        let mut nodes: Vec<(f64, Pt)> = Vec::new();
        for iy in cy - ri..=cy + ri + 1 {
            for ix in cx - ri..=cx + ri + 1 {
                if !self.lat.valid(ix, iy) {
                    continue;
                }
                let q = self.lat.pos(ix as u32, iy as u32);
                if dlen(q, c) > r || q == c {
                    continue;
                }
                // the ball's own centre counts: the clearance that peaks at an interstice centre (§2.2 "a via
                // centre must be an interstice centre"; without it the peak is on the ball, a via in its pad)
                let clr = others.iter().map(|&o| dlen(q, o)).fold(dlen(q, c), f64::min);
                nodes.push((clr, q));
            }
        }
        let best = nodes.iter().map(|x| x.0).fold(0.0, f64::max);
        let mut per: [Option<(f64, Pt)>; 8] = [None; 8];
        for &(clr, q) in &nodes {
            if clr < 0.9 * best {
                continue;
            }
            let ang = ((q.y - c.y) as f64).atan2((q.x - c.x) as f64) + std::f64::consts::PI;
            let o = (ang / std::f64::consts::FRAC_PI_4) as usize % 8;
            if per[o].map_or(true, |x| clr > x.0 || (clr == x.0 && dlen(q, c) < dlen(x.1, c))) {
                per[o] = Some((clr, q));
            }
        }
        let mut out: Vec<Pt> = per.iter().flatten().map(|x| x.1).collect();
        if b.fps[ar.fp as usize].vip {
            out.push(c);
        }
        out
    }

    /// XSITE (design\ITEM12_DECISION.md step 1, `PCBR_PAIR_ESC_XSITE`): E2's sites of `ball` (net `net`) on `span`.
    /// They are `lat` (today's lattice sites) plus the ball's interstice centres within 0.8 ball step. An interstice
    /// centre is a point equidistant from the ball and two angularly adjacent array pads with no pad centre nearer:
    /// a cell centre on a grid, a triangle centre on a staggered field.
    /// - A centre is kept where the padstack in use there (VIAMIN or the class via) is legal.
    /// - Otherwise the site is the nearest legal point on the segment toward the ball, in 5 um steps. It is offered
    ///   when its land's edge is at least the mask web from the ball's own copper (`RULE mask_min_web`, or 0.1 mm
    ///   where the board sets 0): `xs_pt` 1. With `near` it is also offered when closer: `xs_pt` 2.
    fn xsites(&mut self, ai: usize, ball: PadId, net: NetId, span: SpanId, lat: &[Pt]) -> Vec<Pt> {
        let b = &self.chk.board;
        let ar = &self.pe.as_ref().unwrap().arrs[ai];
        let c = b.pads[ball as usize].pos;
        let dnn = ar.dnn as f64;
        let pts: Vec<Pt> = ar.pads.iter().filter(|&&q| q != ball).map(|&q| b.pads[q as usize].pos).filter(|&q| q != c && dlen(q, c) <= 3.0 * dnn).collect();
        let mut nb: Vec<(f64, Pt)> = pts.iter().filter(|&&q| dlen(q, c) <= 1.6 * dnn).map(|&q| (((q.y - c.y) as f64).atan2((q.x - c.x) as f64), q)).collect();
        nb.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap());
        let mut centres: Vec<Pt> = Vec::new();
        for i in 0..nb.len() {
            let ((a1, o1), (a2, o2)) = (nb[i], nb[(i + 1) % nb.len()]);
            let da = if a2 > a1 { a2 - a1 } else { a2 - a1 + std::f64::consts::TAU };
            if nb.len() < 2 || da >= std::f64::consts::PI - 1e-9 {
                continue;
            }
            // the circumcentre of (c, o1, o2), relative to c
            let (bx, by, qx, qy) = ((o1.x - c.x) as f64, (o1.y - c.y) as f64, (o2.x - c.x) as f64, (o2.y - c.y) as f64);
            let d = 2.0 * (bx * qy - by * qx);
            if d.abs() < 1.0 {
                continue;
            }
            let (b2, q2) = (bx * bx + by * by, qx * qx + qy * qy);
            let (ux, uy) = ((qy * b2 - by * q2) / d, (bx * q2 - qx * b2) / d);
            let rad = (ux * ux + uy * uy).sqrt();
            let s = Pt::new(c.x + ux.round() as i64, c.y + uy.round() as i64);
            if rad > 0.8 * dnn || pts.iter().any(|&q| dlen(q, s) < rad - 1000.0) || centres.iter().chain(lat.iter()).any(|&q| dlen(q, s) < 2.0) {
                continue;
            }
            centres.push(s);
        }
        let mut out: Vec<Pt> = lat.to_vec();
        let mut tags: Vec<(Pt, u8)> = Vec::new();
        for s in centres {
            if let Some((q, tag)) = xsite_at(self.chk, ball, net, span, s, self.xsite) {
                out.push(q);
                if tag > 0 {
                    tags.push((q, tag));
                }
            }
        }
        for (q, tag) in tags {
            self.xs_pt.insert((net, span, q), tag);
        }
        out
    }

    /// SPLIT (design\ITEM12_DECISION.md step 2, `PCBR_PAIR_ESC_SPLIT=1`): E3, single-net gate legs on ball layer `l`,
    /// for an end whose shallower ball is at ring 0 or 1. Returns the kept candidates (letter `s`).
    /// - The escape edge is the nearest pad-box edge of the shallower ball (each such edge at a corner); n is its
    ///   outward normal and t runs along it.
    /// - A gate is two neighbouring pads in the row in front of a ball. Its axis (a lane) is the line along n through
    ///   the middle of the free span between their copper. An inner ball takes the 2 lanes nearest to it. An
    ///   outer-row ball takes its own lane (a straight stub), the 2 gaps of its own row nearest to it, or, with the
    ///   apron target, no stub (its pad stays the terminal). Two stubs whose lanes are closer than the two necks'
    ///   half widths + clearance are not a candidate.
    /// - A stub runs from the ball centre at 45° to its lane, then straight along the lane to the apron point. The
    ///   apron point lies beyond the outer row by the outer pads' half extent + the class clearance + half the
    ///   class width.
    ///   - `PCBR_PAIR_ESC_SPLIT_TO=apron`: the apron points are the end's terminals, and the class pair starts there.
    ///   - `exit` (the default): each stub continues from its apron point (the gate mouth) to the terminal of one of
    ///     PE1's 3 best exits that head out on the lanes' own side (every `oct_paths` shape of each leg), and the
    ///     trunk leaves from that exit. Legs that
    ///     would cross (lane order against the exit's) or come closer than the lane floor are not a candidate.
    /// - Width per segment: the class profile where it is legal, else the region job's (S0's neck) on the part of it
    ///   where the class profile is not legal (`gate_widths`). P's widths are chosen with N's stub in the checker at
    ///   N's neck width, then N's against P's final copper.
    /// - With the exit target, a candidate whose two legs would cross (lane order against the exit's) is not made.
    /// - Keep tests, in order: row 30 (`keep_legs`: the judge's pair_neck_mismatch rule and the necked lengths within
    ///   0.45 mm; where the widths as chosen fail it, both members are necked from their balls to one cut point
    ///   each), else `neck`; then `esc_check` (M4, the per-end cap, the site filter). Rank (M8): the longer stub +
    ///   0.5 × the difference + one ball step per site closed.
    /// - At most 6 candidates per end. Two stubs in one lane are not a candidate (that is 3b's coupled form).
    #[allow(clippy::too_many_arguments)]
    fn split_cands(&mut self, job: &PairJob, jn: &PairJob, ai: usize, l: LayerId, tp: &Term, tn: &Term, mid: Pt, far: Pt, cap: Option<f64>, why: &mut &'static str) -> Vec<Cand> {
        let (Some(g), Some(gn)) = (job.geo[l as usize], jn.geo[l as usize]) else { return Vec::new() };
        let b = &self.chk.board;
        let ar = &self.pe.as_ref().unwrap().arrs[ai];
        let (dnn, bx) = (ar.dnn, ar.pbox);
        let pads: Vec<PadId> = ar.pads.clone();
        // the copper box of a pad on layer l
        let cbox = |q: PadId| -> BBox {
            let mut bb = BBox::EMPTY;
            for &sid in &b.pads[q as usize].cu {
                let s = &b.statics[sid as usize];
                if s.layers & layer_bit(l) != 0 {
                    let sb = s.shape.bbox();
                    bb.add_pt(Pt::new(sb.x0, sb.y0));
                    bb.add_pt(Pt::new(sb.x1, sb.y1));
                }
            }
            bb
        };
        let (cp, cn) = (tp.pt, tn.pt);
        let shallow = if ar.depth(cp) <= ar.depth(cn) { cp } else { cn };
        let edges = [(shallow.x - bx.x0, -1i64, 0i64), (bx.x1 - shallow.x, 1, 0), (shallow.y - bx.y0, 0, -1), (bx.y1 - shallow.y, 0, 1)];
        let m0 = edges.iter().map(|x| x.0).min().unwrap_or(0);
        let wcls = (b.profiles[g.pid_p as usize].width).max(b.profiles[g.pid_n as usize].width);
        let ccls = (b.profiles[g.pid_p as usize].clr).max(b.profiles[g.pid_n as usize].clr);
        // two stubs whose lanes are closer than the necks' widths and clearance would touch from the gate to the apron
        let sep_min = (b.profiles[gn.pid_p as usize].width + b.profiles[gn.pid_n as usize].width + 1) / 2 + b.profiles[gn.pid_p as usize].clr.max(b.profiles[gn.pid_n as usize].clr);
        // (lane offsets per ball, apron coordinate, n, t) per escape edge; a lane is (along coordinate, stub?)
        struct Side {
            n: (i64, i64),
            t: (i64, i64),
            apron: i64,
            lanes: [Vec<(i64, bool)>; 2],
        }
        let mut sides: Vec<Side> = Vec::new();
        for &(dist, nx, ny) in &edges {
            if dist - m0 >= dnn / 4 {
                continue;
            }
            let (n, t) = ((nx, ny), (ny.abs(), nx.abs()));
            let out = |q: Pt| q.x * n.0 + q.y * n.1;
            let along = |q: Pt| q.x * t.0 + q.y * t.1;
            let o_edge = pads.iter().map(|&q| out(b.pads[q as usize].pos)).max().unwrap_or(0);
            // the outer row near this end: its copper's half extent along n
            let half_n = pads
                .iter()
                .filter(|&&q| {
                    let p = b.pads[q as usize].pos;
                    out(p) >= o_edge - dnn / 4 && (along(p) - along(shallow)).abs() <= 2 * dnn
                })
                .map(|&q| {
                    let cb = cbox(q);
                    let p = b.pads[q as usize].pos;
                    (out(Pt::new(cb.x1, cb.y1)) - out(p)).abs().max((out(Pt::new(cb.x0, cb.y0)) - out(p)).abs())
                })
                .max()
                .unwrap_or(dnn / 4);
            let apron = o_edge + half_n + ccls + (wcls + 1) / 2;
            let mut lanes: [Vec<(i64, bool)>; 2] = [Vec::new(), Vec::new()];
            for (k, c) in [cp, cn].into_iter().enumerate() {
                let outer = out(c) >= o_edge - dnn / 4;
                if outer {
                    lanes[k].push((along(c), true));
                    if self.split == 2 {
                        lanes[k].push((along(c), false));
                    }
                }
                // the row in front of the ball (an outer-row ball: its own row, whose gaps beside it are lanes too;
                // its straight stub can sit too close beside its partner's lane), by its pads' along coordinate
                let mut front: Vec<PadId> = pads
                    .iter()
                    .copied()
                    .filter(|&q| {
                        let p = b.pads[q as usize].pos;
                        let dz = out(p) - out(c);
                        let row = if outer { dz.abs() <= dnn / 4 } else { dz > dnn / 4 && dz <= dnn * 5 / 4 };
                        row && (along(p) - along(c)).abs() <= dnn * 8 / 5
                    })
                    .collect();
                front.sort_by_key(|&q| along(b.pads[q as usize].pos));
                let mut ms: Vec<i64> = Vec::new();
                for w in front.windows(2) {
                    let (p1, p2) = (b.pads[w[0] as usize].pos, b.pads[w[1] as usize].pos);
                    if along(p2) - along(p1) > dnn * 11 / 5 {
                        continue;
                    }
                    let (b1, b2) = (cbox(w[0]), cbox(w[1]));
                    let hi1 = along(Pt::new(b1.x1, b1.y1)).max(along(Pt::new(b1.x0, b1.y0)));
                    let lo2 = along(Pt::new(b2.x1, b2.y1)).min(along(Pt::new(b2.x0, b2.y0)));
                    ms.push((hi1 + lo2) / 2);
                }
                ms.sort_by_key(|&m| ((m - along(c)).abs(), m));
                lanes[k].extend(ms.into_iter().take(2).map(|m| (m, true)));
            }
            sides.push(Side { n, t, apron, lanes });
        }
        // the stub of a ball at c on lane (m, stub): ball, 45° to the lane, the apron point
        let stub = |s: &Side, c: Pt, m: i64| -> Vec<Pt> {
            let (o, a) = (c.x * s.n.0 + c.y * s.n.1, c.x * s.t.0 + c.y * s.t.1);
            let d = m - a;
            let at = |aa: i64, oo: i64| Pt::new(c.x + (aa - a) * s.t.0 + (oo - o) * s.n.0, c.y + (aa - a) * s.t.1 + (oo - o) * s.n.1);
            let mut pts = vec![c];
            if d != 0 {
                pts.push(at(m, o + d.abs()));
            }
            pts.push(at(m, s.apron));
            pts.dedup();
            pts
        };
        // PE1's exits, best first; each side takes the 3 best that head out along its own normal (an exit on another
        // side would pull the legs back across the ball field)
        let exits_all: Vec<(Term, Term)> = if self.split == 1 { self.exits(job, jn, ai, l, mid, far).0.into_iter().map(|e| (e.tp, e.tn)).collect() } else { Vec::new() };
        // candidate geometry: (estimated rank, P points or none, N points or none, terminals)
        let mut geo: Vec<(f64, Option<Vec<Pt>>, Option<Vec<Pt>>, Term, Term)> = Vec::new();
        let term = |p: Pt| Term { pt: p, layers: layer_bit(l), pad: None, arr: None, dir: None };
        for s in &sides {
            let dside = match s.n {
                (1, 0) => 0usize,
                (-1, 0) => 4,
                (0, 1) => 2,
                _ => 6,
            };
            let exits: Vec<&(Term, Term)> = exits_all.iter().filter(|(a, _)| a.dir.map(|x| x.0) == Some(dside)).take(3).collect();
            for &(mp, sp) in &s.lanes[0] {
                for &(mn, sn) in &s.lanes[1] {
                    if (sp && sn && (mp - mn).abs() < sep_min) || (!sp && !sn) {
                        continue;
                    }
                    let (pp, pn) = (sp.then(|| stub(s, cp, mp)), sn.then(|| stub(s, cn, mn)));
                    if self.split == 2 {
                        let (lp, ln) = (pp.as_ref().map_or(0.0, |x| plen(x)), pn.as_ref().map_or(0.0, |x| plen(x)));
                        let (xt, yt) = (pp.as_ref().map_or(tp.clone(), |x| term(*x.last().unwrap())), pn.as_ref().map_or(tn.clone(), |x| term(*x.last().unwrap())));
                        geo.push((lp.max(ln) + 0.5 * (lp - ln).abs(), pp, pn, xt, yt));
                    } else {
                        for e in &exits {
                            let (etp, etn) = (&e.0, &e.1);
                            let (Some(a), Some(c)) = (&pp, &pn) else { continue };
                            // the two legs may not cross: the exit's P side is the lanes' P side
                            let along = |q: Pt| q.x * s.t.0 + q.y * s.t.1;
                            if (along(*a.last().unwrap()) - along(*c.last().unwrap())).signum() * (along(etp.pt) - along(etn.pt)).signum() < 0 {
                                continue;
                            }
                            // every octilinear shape of each leg; legs that come closer than sep_min are not made
                            for xa in oct_paths(*a.last().unwrap(), etp.pt) {
                                for xc in oct_paths(*c.last().unwrap(), etn.pt) {
                                    let mut fa = a.clone();
                                    fa.extend(xa.iter().copied().skip(1));
                                    fa.dedup();
                                    let mut fc = c.clone();
                                    fc.extend(xc.iter().copied().skip(1));
                                    fc.dedup();
                                    let apart = fa.windows(2).all(|u| fc.windows(2).all(|v| crate::geom::dist::seg_seg(u[0], u[1], v[0], v[1], sep_min, false)));
                                    if !apart {
                                        continue;
                                    }
                                    let (lp, ln) = (plen(&fa), plen(&fc));
                                    geo.push((lp.max(ln) + 0.5 * (lp - ln).abs(), Some(fa), Some(fc), etp.clone(), etn.clone()));
                                }
                            }
                        }
                    }
                }
            }
        }
        geo.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap());
        geo.truncate(ESC_SPLIT_CANDS);
        self.keep_legs(job, jn, l, dnn, geo, cap, why, false)
    }

    /// GATE (design\ITEM12_DECISION.md step 3b, `PCBR_PAIR_ESC_GATE=1`): the coupled pair in one gate on ball layer
    /// `l`, at any depth, letter `g` (ITEM12_A.md 2 (b), the third form). Returns the kept candidates.
    /// - Sides as SPLIT's: the escape edge(s) of the shallower ball S, n outward, t along. The pair is the region
    ///   job's: P and N at hp / hn on either side of a centreline, at the neck widths.
    /// - A gate fits the pair when its free span (between the two pads' copper) is at least hp + hn + half of each
    ///   neck width + two neck clearances.
    /// - Along end (P and N in one row): the centreline is the fitting gate axis of the row in front nearest the
    ///   pair's middle; for an outer-row pair, the middle itself. Each ball runs 45° to its side of the centreline,
    ///   then straight out.
    /// - Across or diagonal end (S in a row in front of the deeper ball D): the centreline is a fitting gate axis
    ///   beside S in S's own row, one each side. D runs 45° to the far side of the axis and straight out through the
    ///   gate. S runs out to the gate mouth (S's copper + the neck clearance + half the neck width beyond S's centre),
    ///   then 45° to the near side, so the pair couples at the mouth.
    /// - Both run on to SPLIT's apron line, whose two points are the end's terminals; the class pair starts there.
    ///   Where a member reaches its lane (or S its mouth) only beyond the apron, as an outer-row ball does when its
    ///   lane lies farther aside than the apron lies out, the terminal line moves out to that point.
    /// - Keep tests and rank as SPLIT's (`keep_legs`), with GATE's own counts. At most 6 candidates per end.
    #[allow(clippy::too_many_arguments)]
    fn gate_cands(&mut self, job: &PairJob, jn: &PairJob, ai: usize, l: LayerId, tp: &Term, tn: &Term, cap: Option<f64>, why: &mut &'static str) -> Vec<Cand> {
        let (Some(g), Some(gn)) = (job.geo[l as usize], jn.geo[l as usize]) else { return Vec::new() };
        let b = &self.chk.board;
        let ar = &self.pe.as_ref().unwrap().arrs[ai];
        let (dnn, bx) = (ar.dnn, ar.pbox);
        let pads: Vec<PadId> = ar.pads.clone();
        // the copper box of a pad on layer l
        let cbox = |q: PadId| -> BBox {
            let mut bb = BBox::EMPTY;
            for &sid in &b.pads[q as usize].cu {
                let s = &b.statics[sid as usize];
                if s.layers & layer_bit(l) != 0 {
                    let sb = s.shape.bbox();
                    bb.add_pt(Pt::new(sb.x0, sb.y0));
                    bb.add_pt(Pt::new(sb.x1, sb.y1));
                }
            }
            bb
        };
        let (cp, cn) = (tp.pt, tn.pt);
        let p_shallow = ar.depth(cp) <= ar.depth(cn);
        let shallow = if p_shallow { cp } else { cn };
        let s_pad = if p_shallow { tp.pad } else { tn.pad };
        let edges = [(shallow.x - bx.x0, -1i64, 0i64), (bx.x1 - shallow.x, 1, 0), (shallow.y - bx.y0, 0, -1), (bx.y1 - shallow.y, 0, 1)];
        let m0 = edges.iter().map(|x| x.0).min().unwrap_or(0);
        let wcls = (b.profiles[g.pid_p as usize].width).max(b.profiles[g.pid_n as usize].width);
        let ccls = (b.profiles[g.pid_p as usize].clr).max(b.profiles[g.pid_n as usize].clr);
        let (wpn, wnn) = (b.profiles[gn.pid_p as usize].width, b.profiles[gn.pid_n as usize].width);
        let cln = b.profiles[gn.pid_p as usize].clr.max(b.profiles[gn.pid_n as usize].clr);
        let (hp, hn) = (gn.hp, gn.hn);
        let need = hp + hn + (wpn + wnn + 1) / 2 + 2 * cln;
        let term = |p: Pt| Term { pt: p, layers: layer_bit(l), pad: None, arr: None, dir: None };
        let mut geo: Vec<(f64, Option<Vec<Pt>>, Option<Vec<Pt>>, Term, Term)> = Vec::new();
        for &(dist, nx, ny) in &edges {
            if dist - m0 >= dnn / 4 {
                continue;
            }
            let (n, t) = ((nx, ny), (ny.abs(), nx.abs()));
            let out = |q: Pt| q.x * n.0 + q.y * n.1;
            let along = |q: Pt| q.x * t.0 + q.y * t.1;
            // the point with these (along, out) coordinates
            let at = |aa: i64, oo: i64| Pt::new(aa * t.0 + oo * n.0, aa * t.1 + oo * n.1);
            let o_edge = pads.iter().map(|&q| out(b.pads[q as usize].pos)).max().unwrap_or(0);
            let half_ext = |q: PadId| {
                let (cb, p) = (cbox(q), b.pads[q as usize].pos);
                (out(Pt::new(cb.x1, cb.y1)) - out(p)).abs().max((out(Pt::new(cb.x0, cb.y0)) - out(p)).abs())
            };
            let half_n = pads
                .iter()
                .filter(|&&q| {
                    let p = b.pads[q as usize].pos;
                    out(p) >= o_edge - dnn / 4 && (along(p) - along(shallow)).abs() <= 2 * dnn
                })
                .map(|&q| half_ext(q))
                .max()
                .unwrap_or(dnn / 4);
            let apron = o_edge + half_n + ccls + (wcls + 1) / 2;
            // the gaps of the row at out-coordinate `orow` near along `a0`: (axis, free span), nearest first
            let gaps = |orow: i64, a0: i64| -> Vec<(i64, i64)> {
                let mut row: Vec<PadId> = pads
                    .iter()
                    .copied()
                    .filter(|&q| {
                        let p = b.pads[q as usize].pos;
                        (out(p) - orow).abs() <= dnn / 4 && (along(p) - a0).abs() <= dnn * 3
                    })
                    .collect();
                row.sort_by_key(|&q| along(b.pads[q as usize].pos));
                let mut v: Vec<(i64, i64)> = Vec::new();
                for w in row.windows(2) {
                    let (p1, p2) = (b.pads[w[0] as usize].pos, b.pads[w[1] as usize].pos);
                    if along(p2) - along(p1) > dnn * 11 / 5 {
                        continue;
                    }
                    let (b1, b2) = (cbox(w[0]), cbox(w[1]));
                    let hi1 = along(Pt::new(b1.x1, b1.y1)).max(along(Pt::new(b1.x0, b1.y0)));
                    let lo2 = along(Pt::new(b2.x1, b2.y1)).min(along(Pt::new(b2.x0, b2.y0)));
                    v.push(((hi1 + lo2) / 2, lo2 - hi1));
                }
                v.sort_by_key(|&(m, _)| ((m - a0).abs(), m));
                v
            };
            // the nearest row in front of out-coordinate `o` near along `a0`
            let front = |o: i64, a0: i64| {
                pads.iter()
                    .map(|&q| b.pads[q as usize].pos)
                    .filter(|&p| out(p) > o + dnn / 4 && (along(p) - a0).abs() <= 2 * dnn)
                    .map(|p| out(p))
                    .min()
            };
            // the out coordinate where a member from ball c reaches `lane` by 45°, at `o_turn` or as soon as it can
            let arrive = |c: Pt, lane: i64, o_turn: i64| (o_turn - (lane - along(c)).abs()).max(out(c)) + (lane - along(c)).abs();
            // a member's path: from ball c, 45° to `lane`, arriving there at out `o_turn` or as soon as it can, then
            // straight out to the terminal line `tout`; None when it would reach the lane only beyond that line
            let leg = |c: Pt, lane: i64, o_turn: i64, tout: i64| -> Option<Vec<Pt>> {
                let (o, a) = (out(c), along(c));
                let d = (lane - a).abs();
                let o0 = (o_turn - d).max(o);
                if o0 + d > tout {
                    return None;
                }
                let mut v = vec![c];
                if o0 > o {
                    v.push(at(a, o0));
                }
                v.push(at(lane, o0 + d));
                v.push(at(lane, tout));
                v.dedup();
                Some(v)
            };
            let (op, on, ap, an) = (out(cp), out(cn), along(cp), along(cn));
            let mut forms: Vec<(Vec<Pt>, Vec<Pt>)> = Vec::new();
            if (op - on).abs() < dnn / 4 {
                // along: P keeps its side of the centreline
                let sg = if ap >= an { 1 } else { -1 };
                let mid = (ap + an) / 2;
                let axes: Vec<i64> = match front(op.max(on), mid) {
                    None => vec![mid],
                    Some(fo) => gaps(fo, mid).into_iter().filter(|&(m, span)| span >= need && (m - mid).abs() <= dnn / 2).map(|x| x.0).take(1).collect(),
                };
                for m in axes {
                    // the terminals: the apron, or the line where the later member reaches its lane when that is beyond
                    let tout = apron.max(arrive(cp, m + sg * hp, op)).max(arrive(cn, m - sg * hn, on));
                    if let (Some(x), Some(y)) = (leg(cp, m + sg * hp, op, tout), leg(cn, m - sg * hn, on, tout)) {
                        forms.push((x, y));
                    }
                }
            } else if let Some(sq) = s_pad {
                // across or diagonal: S in front of D
                let (cs, cd, hs, hd) = if p_shallow { (cp, cn, hp, hn) } else { (cn, cp, hn, hp) };
                let (os, as_) = (out(cs), along(cs));
                let mouth = os + half_ext(sq) + cln + (wpn.max(wnn) + 1) / 2;
                for (m, _) in gaps(os, as_).into_iter().filter(|&(m, span)| span >= need && (m - as_).abs() <= dnn).take(2) {
                    let sg = if m > as_ { 1 } else { -1 };
                    if (m - as_).abs() <= hs {
                        continue;
                    }
                    // the terminals: the apron, or beyond it the mouth or where a member reaches its lane (an outer-row S)
                    let tout = apron.max(mouth).max(arrive(cd, m + sg * hd, out(cd))).max(arrive(cs, m - sg * hs, mouth));
                    let (Some(xd), Some(xs)) = (leg(cd, m + sg * hd, out(cd), tout), leg(cs, m - sg * hs, mouth, tout)) else { continue };
                    forms.push(if p_shallow { (xs, xd) } else { (xd, xs) });
                }
            }
            if self.dbg {
                eprintln!("  esc G L{}: edge {:?}, {} form(s), {}", l, n, forms.len(), if (op - on).abs() < dnn / 4 { "along" } else { "across" });
            }
            for (x, y) in forms {
                let (lp, ln) = (plen(&x), plen(&y));
                let (xt, yt) = (term(*x.last().unwrap()), term(*y.last().unwrap()));
                geo.push((lp.max(ln) + 0.5 * (lp - ln).abs(), Some(x), Some(y), xt, yt));
            }
        }
        geo.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap());
        geo.truncate(ESC_SPLIT_CANDS);
        self.keep_legs(job, jn, l, dnn, geo, cap, why, true)
    }

    /// One outcome of a constructed escape candidate, by reason: SPLIT's (`split_why`) or GATE's (`gate_why`).
    fn leg_why(&mut self, gate: bool, k: &'static str) {
        *(if gate { &mut self.gate_why } else { &mut self.split_why }).entry(k).or_default() += 1;
    }

    /// SPLIT and GATE: the keep tests of constructed escape legs on layer `l`, best estimate first. `geo` holds
    /// (estimated rank, P's path or none, N's path or none, P's terminal, N's terminal).
    /// - Widths per segment (`gate_widths`): P's are chosen with N's path in the checker at N's neck width, then N's
    ///   against P's final copper.
    /// - Row 30 (`neck_ok`): the judge's pair_neck_mismatch rule (fab_floor v2) on this end's copper, and row 30's
    ///   own necked lengths within 0.45 mm. Where the widths as chosen fail it, both members are necked from their
    ///   balls to one cut point each (`neck_cut`); else `neck`.
    /// - Then `esc_check` (M4, the per-end cap, the site filter). Kept: rank = the longer path + 0.5 × the difference +
    ///   one ball step per site closed.
    #[allow(clippy::too_many_arguments, clippy::type_complexity)]
    fn keep_legs(&mut self, job: &PairJob, jn: &PairJob, l: LayerId, dnn: i64, geo: Vec<(f64, Option<Vec<Pt>>, Option<Vec<Pt>>, Term, Term)>, cap: Option<f64>, why: &mut &'static str, gate: bool) -> Vec<Cand> {
        let (Some(g), Some(gn)) = (job.geo[l as usize], jn.geo[l as usize]) else { return Vec::new() };
        let lab = if gate { "G" } else { "E3" };
        let mut out: Vec<Cand> = Vec::new();
        for (_, pp, pn, xt, yt) in geo {
            if gate {
                self.gate_tried += 1;
            } else {
                self.split_tried += 1;
            }
            // per segment: the class profile where legal, else the region job's; the partner's stub in the checker
            let mut tmp: Vec<ItemId> = Vec::new();
            let mut ok = true;
            // the stubs as split into class and neck pieces: (from, to, profile) per member
            let mut parts: [Vec<(Pt, Pt, ProfId)>; 2] = [Vec::new(), Vec::new()];
            // while P's widths are chosen, N's stub stands in at its neck width: a class piece that is legal alone
            // can block N's lane beside P's pad. N is then chosen against P's final copper.
            let mut proxy: [Vec<ItemId>; 2] = [Vec::new(), Vec::new()];
            for (k, path) in [(0usize, &pp), (1, &pn)] {
                let Some(path) = path else { continue };
                let (is_p, net) = (k == 0, if k == 0 { job.p } else { job.n });
                for w in path.windows(2) {
                    if w[0] != w[1] {
                        proxy[k].push(self.chk.add_segment(gn.pid(is_p), l, w[0], w[1], net, "-"));
                    }
                }
            }
            for (k, path) in [(0usize, &pp), (1, &pn)] {
                for id in std::mem::take(&mut proxy[k]) {
                    self.chk.remove(id);
                }
                let Some(path) = path else { continue };
                let (is_p, net) = (k == 0, if k == 0 { job.p } else { job.n });
                for w in path.windows(2) {
                    let Some(ps) = self.gate_widths(g.pid(is_p), gn.pid(is_p), l, w[0], w[1], net, lab) else {
                        ok = false;
                        break;
                    };
                    for (a, e, pid) in ps {
                        tmp.push(self.chk.add_segment(pid, l, a, e, net, "-"));
                        parts[k].push((a, e, pid));
                    }
                }
                if !ok {
                    break;
                }
            }
            for id in tmp.into_iter().chain(proxy.into_iter().flatten()) {
                self.chk.remove(id);
            }
            if !ok {
                self.leg_why(gate, "legal");
                continue;
            }
            // row 30 (ITEM12_A.md 2 (b)) as the judge's pair_neck_mismatch, fab_floor v2, and row 30's own lengths
            // (`neck_ok`). On the widths as chosen; otherwise both members are necked from their balls to one cut
            // point each (`neck_cut`); else `neck`
            let cpid = [g.pid_p, g.pid_n];
            if !self.neck_ok(&parts, cpid) {
                match self.neck_cut(job, l, &parts, cpid, [gn.pid_p, gn.pid_n]) {
                    Some(v) => parts = v,
                    None => {
                        self.leg_why(gate, "neck");
                        if self.dbg {
                            let nk = |k: usize| self.neck_trans(&parts[k], cpid[k]);
                            eprintln!("  esc {} L{}: candidate refused: neck (P necked {:.0} at {:?}, N necked {:.0} at {:?})", lab, l, nk(0).0, nk(0).1, nk(1).0, nk(1).1);
                        }
                        *why = "neck";
                        continue;
                    }
                }
            }
            // each member's final path and the profile of each of its segments
            let mut spid: Vec<((NetId, LayerId, Pt, Pt), ProfId)> = Vec::new();
            let mut fin: [Option<Vec<Pt>>; 2] = [None, None];
            for (k, path) in [(0usize, &pp), (1, &pn)] {
                let Some(path) = path else { continue };
                let net = if k == 0 { job.p } else { job.n };
                let mut pts: Vec<Pt> = vec![path[0]];
                for &(a, e, pid) in &parts[k] {
                    spid.push(((net, l, a, e), pid));
                    pts.push(e);
                }
                fin[k] = Some(pts);
            }
            let [pp, pn] = fin;
            let pieces: Pieces = [(true, &pp), (false, &pn)].into_iter().filter_map(|(is_p, x)| x.clone().map(|v| (is_p, l, v))).collect();
            // esc_check emits with the region job: the class-profile segments go in as overrides while it runs
            let mut added: Vec<(NetId, LayerId, Pt, Pt)> = Vec::new();
            for &(key, pid) in &spid {
                let rpid = if key.0 == job.p { gn.pid_p } else { gn.pid_n };
                if pid != rpid && self.pid_over.insert(key, pid).is_none() {
                    added.push(key);
                }
            }
            let r = self.esc_check(job, jn, &pieces, &Vec::new(), cap);
            for k in added {
                self.pid_over.remove(&k);
            }
            match r {
                Ok(nc) => {
                    let (lp, ln) = (pp.as_ref().map_or(0.0, |x| plen(x)), pn.as_ref().map_or(0.0, |x| plen(x)));
                    self.leg_why(gate, "kept");
                    out.push(Cand { rank: lp.max(ln) + 0.5 * (lp - ln).abs() + dnn as f64 * nc as f64, tp: xt, tn: yt, pieces, vias: Vec::new(), spid });
                }
                Err(e) => {
                    self.leg_why(gate, e);
                    if self.dbg {
                        eprintln!("  esc {} L{}: candidate refused: {}", lab, l, e);
                    }
                    *why = e;
                }
            }
        }
        out
    }

    /// SPLIT and GATE, row 30 as the judge's pair_neck_mismatch (fab_floor v2: judge a8d2baa, tools\fab_floor.py
    /// lines 256–286): a member's necked length on one end's pieces `v` (pieces narrower than its class profile
    /// `cpid`), and its neck-to-class transitions. A transition is the end of a neck piece shared with a class piece,
    /// or the member's last point after a neck piece, where the class trunk starts. The ball is a pad, not a track,
    /// so it is never a transition.
    fn neck_trans(&self, v: &[(Pt, Pt, ProfId)], cpid: ProfId) -> (f64, Vec<Pt>) {
        let pf = &self.chk.board.profiles;
        let w: Vec<&(Pt, Pt, ProfId)> = v.iter().filter(|x| x.0 != x.1).collect();
        let nk = |x: &(Pt, Pt, ProfId)| pf[x.2 as usize].width < pf[cpid as usize].width;
        let mut len = 0.0;
        let mut t = Vec::new();
        for i in 0..w.len() {
            let here = nk(w[i]);
            if here {
                len += dlen(w[i].0, w[i].1);
            }
            if w.get(i + 1).map_or(here, |x| nk(x) != here) {
                t.push(w[i].1);
            }
        }
        (len, t)
    }

    /// Row 30's keep test on one end's pieces (P's, N's).
    /// - The judge's rule: when either member necks, both do, and each transition of one member has one of the
    ///   other's within PNM_TOL.
    /// - Row 30's own text: the necked lengths differ by at most SPLIT_NECK_BAL.
    fn neck_ok(&self, parts: &[Vec<(Pt, Pt, ProfId)>; 2], cpid: [ProfId; 2]) -> bool {
        let (a, b) = (self.neck_trans(&parts[0], cpid[0]), self.neck_trans(&parts[1], cpid[1]));
        if a.0 == 0.0 && b.0 == 0.0 {
            return true;
        }
        if (a.0 == 0.0) != (b.0 == 0.0) || (a.0 - b.0).abs() > SPLIT_NECK_BAL {
            return false;
        }
        let tol2 = (PNM_TOL as i128) * (PNM_TOL as i128);
        let near = |p: &Pt, q: &[Pt]| {
            q.iter().any(|u| {
                let (dx, dy) = ((p.x - u.x) as i128, (p.y - u.y) as i128);
                dx * dx + dy * dy <= tol2
            })
        };
        a.1.iter().all(|p| near(p, &b.1)) && b.1.iter().all(|p| near(p, &a.1))
    }

    /// Row 30 where the widths as chosen fail `neck_ok`.
    /// - Each member is necked from its ball to one cut point and runs at class width beyond it. A cut point lies
    ///   at or after the member's last neck piece: piece ends, and eighths of each piece. The two cuts are then the
    ///   members' only transitions.
    /// - Pairs of cuts within PNM_TOL of each other, whose necked lengths differ by at most SPLIT_NECK_BAL, are
    ///   tried least neck first, at most 12 of them.
    /// - The first pair whose pieces are all legal, each member against the partner's new pieces, is taken.
    /// - None when a member has no stub or no neck profile, or when no pair passes.
    fn neck_cut(&mut self, job: &PairJob, l: LayerId, parts: &[Vec<(Pt, Pt, ProfId)>; 2], cpid: [ProfId; 2], npid: [ProfId; 2]) -> Option<[Vec<(Pt, Pt, ProfId)>; 2]> {
        // (cut point, piece index, necked length) per member, and its pieces
        let mut cands: [Vec<(Pt, usize, f64)>; 2] = [Vec::new(), Vec::new()];
        let mut ws: [Vec<(Pt, Pt, ProfId)>; 2] = [Vec::new(), Vec::new()];
        {
            let pf = &self.chk.board.profiles;
            for k in 0..2 {
                let wc = pf[cpid[k] as usize].width;
                let w: Vec<(Pt, Pt, ProfId)> = parts[k].iter().copied().filter(|x| x.0 != x.1).collect();
                if w.is_empty() || pf[npid[k] as usize].width >= wc {
                    return None;
                }
                let last = w.iter().rposition(|x| pf[x.2 as usize].width < wc);
                let mut before = 0.0;
                for (j, &(a, e, _)) in w.iter().enumerate() {
                    let (dx, dy) = (e.x - a.x, e.y - a.y);
                    let n = dx.abs().max(dy.abs());
                    let octi = dx == 0 || dy == 0 || dx.abs() == dy.abs();
                    let u = (dx.signum(), dy.signum());
                    let unit = ((u.0 * u.0 + u.1 * u.1) as f64).sqrt();
                    if last.map_or(true, |i| j >= i) {
                        let ks: Vec<i64> = if last == Some(j) || !octi {
                            vec![n]
                        } else {
                            let st = (n / 8).max(1);
                            (1..=n / st).map(|i| i * st).chain([n]).collect()
                        };
                        for kk in ks {
                            let (c, at) = if kk >= n { (e, dlen(a, e)) } else { (Pt::new(a.x + kk * u.0, a.y + kk * u.1), kk as f64 * unit) };
                            cands[k].push((c, j, before + at));
                        }
                    }
                    before += dlen(a, e);
                }
                cands[k].dedup_by_key(|x| x.0);
                ws[k] = w;
            }
        }
        let tol2 = (PNM_TOL as i128) * (PNM_TOL as i128);
        let mut pairs: Vec<(f64, usize, usize)> = Vec::new();
        for (i, a) in cands[0].iter().enumerate() {
            for (j, b) in cands[1].iter().enumerate() {
                let (dx, dy) = ((a.0.x - b.0.x) as i128, (a.0.y - b.0.y) as i128);
                if dx * dx + dy * dy <= tol2 && (a.2 - b.2).abs() <= SPLIT_NECK_BAL {
                    pairs.push((a.2 + b.2, i, j));
                }
            }
        }
        pairs.sort_by(|x, y| x.0.partial_cmp(&y.0).unwrap().then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2)));
        let nets = [job.p, job.n];
        for &(_, i, j) in pairs.iter().take(12) {
            let cut = [cands[0][i], cands[1][j]];
            let mut v: [Vec<(Pt, Pt, ProfId)>; 2] = [Vec::new(), Vec::new()];
            for k in 0..2 {
                let (c, jj, _) = cut[k];
                for (q, &(a, e, pid)) in ws[k].iter().enumerate() {
                    if q < jj {
                        v[k].push((a, e, npid[k]));
                    } else if q == jj {
                        if c != a {
                            v[k].push((a, c, npid[k]));
                        }
                        if c != e {
                            v[k].push((c, e, pid));
                        }
                    } else {
                        v[k].push((a, e, pid));
                    }
                }
            }
            let mut legal = true;
            for k in 0..2 {
                let ids: Vec<ItemId> = v[1 - k].iter().map(|&(a, e, pid)| self.chk.add_segment(pid, l, a, e, nets[1 - k], "-")).collect();
                legal = v[k].iter().all(|&(a, e, pid)| self.chk.legal_segment(pid, l, a, e, nets[k]).is_empty());
                for id in ids {
                    self.chk.remove(id);
                }
                if !legal {
                    break;
                }
            }
            if legal {
                return Some(v);
            }
        }
        None
    }

    /// SPLIT: one stub segment a-b on layer `l` as (from, to, profile) pieces. It takes the class profile `pc` where
    /// the whole segment is legal. Otherwise it takes the longest class-legal piece from each end (bisection on the
    /// octilinear 1 nm step) with the neck profile `pn` between them, so only the gate passage is necked and the neck
    /// stays inside its region. None when that middle is not legal at the neck either (`legal`).
    #[allow(clippy::too_many_arguments)]
    fn gate_widths(&self, pc: ProfId, pn: ProfId, l: LayerId, a: Pt, b: Pt, net: NetId, lab: &str) -> Option<Vec<(Pt, Pt, ProfId)>> {
        let ok = |pid: ProfId, x: Pt, y: Pt| x == y || self.chk.legal_segment(pid, l, x, y, net).is_empty();
        let refuse = |x: Pt, y: Pt| {
            if self.dbg {
                let c = self.chk.legal_segment(pn, l, x, y, net).first().copied();
                // a routed conflict: its net, geometry, half width and clearance
                let it = if let Some(crate::check::Conflict::Routed(id, _)) = c { self.chk.routed.get(id).map(|it| format!("net {} {:?} r {} clr {}", it.net, it.geom, it.r, it.clr)) } else { None };
                let (w, cl) = (self.chk.board.profiles[pn as usize].width, self.chk.board.profiles[pn as usize].clr);
                eprintln!("  esc {} L{}: segment {:?}-{:?} of net {} refused at the neck (w {} clr {}): {:?} {:?}", lab, l, x, y, net, w, cl, c, it);
            }
            None
        };
        if ok(pc, a, b) {
            return Some(vec![(a, b, pc)]);
        }
        let (dx, dy) = (b.x - a.x, b.y - a.y);
        let n = dx.abs().max(dy.abs());
        if pn == pc || n == 0 || !(dx == 0 || dy == 0 || dx.abs() == dy.abs()) {
            return if pn != pc && ok(pn, a, b) { Some(vec![(a, b, pn)]) } else { refuse(a, b) };
        }
        let u = (dx.signum(), dy.signum());
        let at = |k: i64| Pt::new(a.x + k * u.0, a.y + k * u.1);
        // the class piece from a: legal up to k1, not at k1 + 1
        let (mut lo, mut hi) = (0i64, n);
        while hi - lo > 1 {
            let m = (lo + hi) / 2;
            if ok(pc, a, at(m)) {
                lo = m;
            } else {
                hi = m;
            }
        }
        let k1 = lo;
        // the class piece to b: from k2 on
        let (mut lo, mut hi) = (k1, n);
        if ok(pc, at(k1), b) {
            hi = k1;
        }
        while hi - lo > 1 {
            let m = (lo + hi) / 2;
            if ok(pc, at(m), b) {
                hi = m;
            } else {
                lo = m;
            }
        }
        let k2 = hi;
        if k2 > k1 && !ok(pn, at(k1), at(k2)) {
            return refuse(at(k1), at(k2));
        }
        let mut out = Vec::new();
        if k1 > 0 {
            out.push((a, at(k1), pc));
        }
        if k2 > k1 {
            out.push((at(k1), at(k2), pn));
        }
        if k2 < n {
            out.push((at(k2), b, pc));
        }
        Some(out)
    }

    /// M3 (CROSS_PAIR_ESC_A_on_B.md): the VIAMIN padstacks of an E2 site pair (P's via at `vp`, N's at `vn`) where
    /// `Board::via_min` gives one, entered in `via_pad`; the keys it added (the caller takes them back on refusal).
    fn site_pads(&mut self, job: &PairJob, span: SpanId, vp: Pt, vn: Pt) -> Vec<(NetId, SpanId, Pt)> {
        let mut added = Vec::new();
        for (net, p) in [(job.p, vp), (job.n, vn)] {
            let cls = self.chk.board.nets[net as usize].cls;
            if let Some(pad) = self.chk.board.via_min(cls, span, p) {
                if self.via_pad.insert((net, span, p), pad).is_none() {
                    added.push((net, span, p));
                }
            }
        }
        added
    }

    /// PCBR_PAIR_DEBUG only: why `dogbone_try` refuses a site pair (its steps in order, the first failing one).
    #[allow(clippy::too_many_arguments)]
    fn dgb_why(&mut self, jn: &PairJob, g: &Geo, l: LayerId, span: SpanId, tp: &Term, tn: &Term, vp: Pt, vn: Pt) -> String {
        let (p, n) = (jn.p, jn.n);
        if self.chk.via_rule(p, span, vp).is_none() || self.chk.via_rule(n, span, vn).is_none() {
            return "viarule".into();
        }
        let first = |v: Vec<crate::check::Conflict>| {
            v.first().map_or(String::new(), |c| match c {
                crate::check::Conflict::Static(_, r) => format!("static-{:?}", r),
                crate::check::Conflict::Routed(_, r) => format!("routed-{:?}", r),
                crate::check::Conflict::Rule(k) => format!("rule-{:?}", k),
            })
        };
        let added = self.site_pads(jn, span, vp, vn);
        let r = self.dgb_why_steps(&first, g, l, span, tp, tn, vp, vn, p, n);
        for k in added {
            self.via_pad.remove(&k);
        }
        r
    }

    #[allow(clippy::too_many_arguments)]
    fn dgb_why_steps(&mut self, first: &dyn Fn(Vec<crate::check::Conflict>) -> String, g: &Geo, l: LayerId, span: SpanId, tp: &Term, tn: &Term, vp: Pt, vn: Pt, p: NetId, n: NetId) -> String {
        let cv = self.via_legal(span, vp, p);
        if !cv.is_empty() {
            return format!("pvia:{}", first(cv));
        }
        let stub_ok = |me: &Self, is_p: bool, a: Pt, b: Pt, net: NetId| -> Option<String> {
            let paths = oct_paths(a, b);
            let mut last = String::from("long");
            for path in paths.into_iter().take(6) {
                if plen(&path) > STUB_MAX {
                    continue;
                }
                let bad = path.windows(2).filter(|w| w[0] != w[1]).map(|w| me.chk.legal_segment(g.pid(is_p), l, w[0], w[1], net)).find(|c| !c.is_empty());
                match bad {
                    None => return None,
                    Some(c) => last = first(c),
                }
            }
            Some(last)
        };
        if let Some(r) = stub_ok(self, true, tp.pt, vp, p) {
            return format!("pstub:{}", r);
        }
        let sp = oct_paths(tp.pt, vp).into_iter().take(6).find(|path| plen(path) <= STUB_MAX && path.windows(2).all(|w| w[0] == w[1] || self.chk.legal_segment(g.pid_p, l, w[0], w[1], p).is_empty())).unwrap();
        let mut tmp: Vec<ItemId> = Vec::new();
        for w in sp.windows(2) {
            if w[0] != w[1] {
                tmp.push(self.chk.add_segment(g.pid_p, l, w[0], w[1], p, "-"));
            }
        }
        tmp.extend(self.via_add(span, vp, p));
        let cv = self.via_legal(span, vn, n);
        let r = if !cv.is_empty() { Some(format!("nvia:{}", first(cv))) } else { stub_ok(self, false, tn.pt, vn, n).map(|r| format!("nstub:{}", r)) };
        for id in tmp {
            self.chk.remove(id);
        }
        r.unwrap_or_else(|| "couple".into())
    }

    /// Sites of the arrays that the copper closes (not closed yet, and near a ball the model serves), and whether
    /// every ball the model serves (but the current pair's) still matches a site with them closed.
    fn site_test(&self, tracks: &[(Pt, Pt, i64)], vias: &[(Pt, i64)]) -> (usize, bool) {
        let pe = self.pe.as_ref().unwrap();
        let mut bb = BBox::EMPTY;
        for &(a, b, _) in tracks {
            bb.add_pt(a);
            bb.add_pt(b);
        }
        for &(v, _) in vias {
            bb.add_pt(v);
        }
        let (mut n, mut ok) = (0, true);
        for ar in &pe.arrs {
            if !ar.grid || ar.sites.is_empty() || !ar.region.overlaps(&bb) {
                continue;
            }
            let mut newly: HashSet<usize> = HashSet::new();
            for (si, &s) in ar.sites.iter().enumerate() {
                if ar.closed[si] || ar.srad[si] == 0 {
                    continue;
                }
                let r = ar.srad[si] as f64;
                let hit = tracks.iter().any(|&(a, b, hw)| seg_dist(s, a, b) - (hw as f64) < r) || vias.iter().any(|&(v, vr)| dlen(s, v) - (vr as f64) < r);
                if hit {
                    newly.insert(si);
                }
            }
            if newly.is_empty() {
                continue;
            }
            let (cp, cn) = pe.cur;
            let free = |bi: usize| !ar.need[bi].live || ar.need[bi].net == cp || ar.need[bi].net == cn;
            n += newly.len();
            if !pe.sites_on || !ok {
                continue;
            }
            let (mut ms, mut mb) = (ar.mate_s.clone(), ar.mate_b.clone());
            let mut lost: Vec<usize> = Vec::new();
            for &si in &newly {
                let o = ms[si];
                if o != NONE && !free(o) {
                    ms[si] = NONE;
                    mb[o] = NONE;
                    lost.push(o);
                }
            }
            lost.sort_unstable();
            for o in lost {
                let mut seen = vec![false; ar.sites.len()];
                if !augment(&ar.need, &ar.closed, &newly, &mut ms, &mut mb, &free, o, &mut seen) {
                    ok = false;
                    break;
                }
            }
        }
        (n, ok)
    }

    /// The copper of a kept pair: its balls leave the site model, the sites it closes are closed, and the balls they
    /// served are matched again (those left without a site leave the model: `Pe::lost`).
    pub(super) fn site_keep(&mut self, em: &Emitted, p: NetId, n: NetId) {
        let tracks: Vec<(Pt, Pt, i64)> = em.tracks.iter().map(|t| (t.a, t.b, (t.width + 1) / 2)).collect();
        let vias: Vec<(Pt, i64)> = em.vias.iter().map(|v| (v.p, (v.dia + 1) / 2)).collect();
        let Some(pe) = self.pe.as_mut() else { return };
        let mut bb = BBox::EMPTY;
        for &(a, b, _) in &tracks {
            bb.add_pt(a);
            bb.add_pt(b);
        }
        for &(v, _) in &vias {
            bb.add_pt(v);
        }
        let mut lost_n = 0;
        for ar in pe.arrs.iter_mut() {
            if !ar.grid || ar.sites.is_empty() {
                continue;
            }
            let mut redo: Vec<usize> = Vec::new();
            for bi in 0..ar.need.len() {
                if ar.need[bi].live && (ar.need[bi].net == p || ar.need[bi].net == n) {
                    ar.need[bi].live = false;
                    if ar.mate_b[bi] != NONE {
                        let s = ar.mate_b[bi];
                        ar.mate_s[s] = NONE;
                        ar.mate_b[bi] = NONE;
                    }
                }
            }
            if !ar.region.overlaps(&bb) {
                continue;
            }
            for si in 0..ar.sites.len() {
                if ar.closed[si] || ar.srad[si] == 0 {
                    continue;
                }
                let s = ar.sites[si];
                let r = ar.srad[si] as f64;
                if tracks.iter().any(|&(a, b, hw)| seg_dist(s, a, b) - (hw as f64) < r) || vias.iter().any(|&(v, vr)| dlen(s, v) - (vr as f64) < r) {
                    ar.closed[si] = true;
                    let o = ar.mate_s[si];
                    if o != NONE {
                        ar.mate_s[si] = NONE;
                        ar.mate_b[o] = NONE;
                        redo.push(o);
                    }
                }
            }
            redo.sort_unstable();
            let none = HashSet::new();
            for o in redo {
                let mut seen = vec![false; ar.sites.len()];
                let (need, closed) = (&ar.need, &ar.closed);
                if !augment(need, closed, &none, &mut ar.mate_s, &mut ar.mate_b, &|bi: usize| !need[bi].live, o, &mut seen) {
                    ar.need[o].live = false;
                    lost_n += 1;
                }
            }
        }
        pe.lost += lost_n;
    }

    /// One escape stage's searches from `src` (region job, a side of P each) to the exits' inward ports; each found
    /// path realised. (cost, exit index, pieces) per side; the pops and whether the cap stopped a search.
    fn esc_search(&mut self, jn: &PairJob, src: &[Port], ex: &[Exit], pops: &mut usize, capped: &mut bool) -> Vec<(f64, usize, Pieces, PVias)> {
        let mut out = Vec::new();
        let tports: Vec<Port> = ex.iter().map(|e| e.port.clone()).collect();
        for sigma in [1i64, -1] {
            let sps: Vec<&Port> = src.iter().filter(|p| p.sigma == sigma).collect();
            let tps: Vec<(usize, &Port)> = tports.iter().enumerate().filter(|(_, p)| p.sigma == -sigma).collect();
            if sps.is_empty() || tps.is_empty() {
                continue;
            }
            let tv: Vec<&Port> = tps.iter().map(|x| x.1).collect();
            let ts = Instant::now();
            let (res, np) = self.search(jn, &sps, &tv, sigma);
            self.prof.search_s += ts.elapsed().as_secs_f64();
            self.prof.searches += 1;
            self.prof.pops += np as u64;
            *pops += np;
            if np > self.max_pops {
                *capped = true;
            }
            let Some((chain, si, ti, cost, ai, aj)) = res else { continue };
            let (mut sp, mut tp) = (sps[si].clone(), tv[ti].clone());
            for (port, k) in [(&mut sp, ai), (&mut tp, aj)] {
                if k > 0 {
                    let (lp, ln, u, skew) = port.alts[k].clone();
                    (port.leg_p, port.leg_n, port.u, port.skew) = (lp, ln, u, skew);
                }
            }
            let tr = Instant::now();
            let rz = self.realise(jn, &chain, &sp, &tp, sigma);
            self.prof.realise_s += tr.elapsed().as_secs_f64();
            if let Some((pieces, vias)) = rz {
                out.push((cost, tps[ti].0, pieces, vias));
            }
        }
        out
    }

    /// A candidate's checks with its copper in the checker: M4 (no coupling outside the gap window), the uncoupled
    /// cap, the site filter. Ok(sites closed) or the reason.
    fn esc_check(&mut self, job: &PairJob, jn: &PairJob, pieces: &Pieces, vias: &PVias, cap: Option<f64>) -> Result<usize, &'static str> {
        let Some(em) = self.emit(jn, pieces, vias) else { return Err("emit") };
        let mut r = Routes::new(self.chk.board.hash, "pair");
        r.tracks.extend(em.tracks.iter().cloned());
        r.vias.extend(em.vias.iter().cloned());
        let eps = self.chk.board.rules.kicad_eps;
        let d = length::diff_pair(&*self.chk, &r, &em.ids, job.p, job.n, None, eps);
        let in_win = |c: &length::DpCoupled| {
            let (lo, _, hi) = job.rules.gap[c.layer as usize];
            !(lo.is_some_and(|m| c.gap < m - eps) || hi.is_some_and(|m| c.gap > m + eps))
        };
        let bad = d.coupled.iter().filter(|c| !in_win(c)).count();
        let coupled: i64 = d.coupled.iter().filter(|c| in_win(c)).map(|c| c.len_n).sum();
        let unc = (d.total_p.max(d.total_n) - coupled) as f64;
        let tracks: Vec<(Pt, Pt, i64)> = em.tracks.iter().map(|t| (t.a, t.b, (t.width + 1) / 2)).collect();
        let vs: Vec<(Pt, i64)> = em.vias.iter().map(|v| (v.p, (v.dia + 1) / 2)).collect();
        self.unemit(&em);
        if bad > 0 {
            return Err("gap");
        }
        if cap.is_some_and(|c| unc > c) {
            return Err("cap");
        }
        let (n, ok) = self.site_test(&tracks, &vs);
        if !ok {
            return Err("site");
        }
        Ok(n)
    }

    /// Escape of one array end (terminals `tp`, `tn` at the balls) of array `ai`: Ok(exit terminals, copper, letter)
    /// or the reason of the last stage tried.
    #[allow(clippy::too_many_arguments)]
    fn escape_end(&mut self, job: &PairJob, jn: &PairJob, ai: usize, depth: i64, tp: &Term, tn: &Term, far: Pt, cap: Option<f64>, pops: &mut usize) -> Result<(Term, Term, Pieces, PVias, char), &'static str> {
        let (Some(bp), Some(bn)) = (tp.pad, tn.pad) else { return Err("nopath") };
        let mid = Pt::new((tp.pt.x + tn.pt.x) / 2, (tp.pt.y + tn.pt.y) / 2);
        let lball = tp.layers & tn.layers;
        // M10's ladder; SPLIT (stage 3, E3) goes between E1 and E2 at rings 0–1; GATE (stage 4, the coupled pair in
        // one gate) runs at any depth
        let mut order: Vec<u8> = if depth <= 1 {
            if self.split > 0 {
                vec![1, 3, 2]
            } else {
                vec![1, 2]
            }
        } else {
            vec![2, 1]
        };
        if self.gate {
            // the stubs' place in ITEM12_A.md 2 (b)'s ladder: after E1 at rings 0–1, before E3 (the coupled form
            // leaves no skew); last at deeper ends
            if depth <= 1 {
                order.insert(1, 4);
            } else {
                order.push(4);
            }
        }
        let dnn = self.pe.as_ref().unwrap().arrs[ai].dnn as f64;
        let mut why: &'static str = "noexit";
        let sigl: LayerSet = self.sig.iter().fold(0, |m, &x| m | layer_bit(x));
        if self.dbg {
            let ar = &self.pe.as_ref().unwrap().arrs[ai];
            eprintln!(
                "  esc end: array {} ({}), depth {}, balls {:?} {:?}, dnn {}, region {:?}, grid {}, cap {:?}",
                ai,
                self.chk.board.fps[ar.fp as usize].reference,
                depth,
                tp.pt,
                tn.pt,
                ar.dnn,
                ar.region,
                ar.grid,
                cap
            );
        }
        for stage in order {
            let mut cands: Vec<Cand> = Vec::new();
            let mut capped = false;
            let mut any_exit = false;
            let mut taper = 0;
            if stage == 4 {
                // GATE (3b): the coupled pair in one gate, on a ball layer
                for &l in &self.sig.clone() {
                    if lball & layer_bit(l) == 0 {
                        continue;
                    }
                    any_exit = true;
                    let found = self.gate_cands(job, jn, ai, l, tp, tn, cap, &mut why);
                    if self.dbg {
                        eprintln!("  esc G L{}: {} kept candidates", l, found.len());
                    }
                    cands.extend(found);
                }
            } else if stage == 3 {
                // E3 (SPLIT): single-net gate legs on a ball layer
                for &l in &self.sig.clone() {
                    if lball & layer_bit(l) == 0 {
                        continue;
                    }
                    any_exit = true;
                    let found = self.split_cands(job, jn, ai, l, tp, tn, mid, far, cap, &mut why);
                    if self.dbg {
                        eprintln!("  esc E3 L{}: {} kept candidates", l, found.len());
                    }
                    cands.extend(found);
                }
            } else if stage == 1 {
                // E1: on a ball layer
                let src = self.ports(jn, tp, tn, self.keep_ports);
                for &l in &self.sig.clone() {
                    if lball & layer_bit(l) == 0 {
                        continue;
                    }
                    let (ex, tr) = self.exits(job, jn, ai, l, mid, far);
                    taper += tr;
                    if self.dbg {
                        eprintln!("  esc E1 L{}: exits {} (taper refused {}), ball ports {}", l, ex.len(), tr, src.len());
                    }
                    if ex.is_empty() {
                        continue;
                    }
                    any_exit = true;
                    if src.is_empty() {
                        continue;
                    }
                    let found = self.esc_search(jn, &src, &ex, pops, &mut capped);
                    if self.dbg {
                        eprintln!("  esc E1 L{}: {} realised paths, capped {}", l, found.len(), capped);
                    }
                    for (cost, ei, pieces, vias) in found {
                        match self.esc_check(job, jn, &pieces, &vias, cap) {
                            Ok(n) => cands.push(Cand { rank: cost + dnn * n as f64, tp: ex[ei].tp.clone(), tn: ex[ei].tn.clone(), pieces, vias, spid: Vec::new() }),
                            Err(r) => {
                                if self.dbg {
                                    eprintln!("  esc E1 L{}: candidate refused: {}", l, r);
                                }
                                why = r
                            }
                        }
                    }
                }
                if cands.is_empty() && any_exit && (why == "noexit" || why == "emit") {
                    why = if src.is_empty() || !capped { "nopath" } else { "pops" };
                }
            } else {
                // E2: a via pair at interstice sites, then on the span's other layers
                if tp.layers.count_ones() != 1 || tp.layers != tn.layers {
                    continue;
                }
                let l = tp.layers.trailing_zeros() as LayerId;
                let Some(gb) = jn.geo[l as usize] else { continue };
                let (sp, sn) = (self.via_sites(ai, bp), self.via_sites(ai, bn));
                let site_pairs = |sp: &[Pt], sn: &[Pt]| -> Vec<(f64, Pt, Pt)> {
                    let mut pairs: Vec<(f64, Pt, Pt)> = Vec::new();
                    for &vp in sp {
                        for &vn in sn {
                            if vp == vn {
                                continue;
                            }
                            let (dp, dn) = (dlen(tp.pt, vp), dlen(tn.pt, vn));
                            pairs.push((dp.max(dn) + 0.5 * (dp - dn).abs(), vp, vn));
                        }
                    }
                    pairs.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
                    pairs
                };
                let pairs = site_pairs(&sp, &sn);
                let bd = &self.chk.board;
                let mut spans: Vec<SpanId> = (0..bd.spans.len() as SpanId)
                    .filter(|&s| {
                        let lm = bd.spans[s as usize].layers() & sigl;
                        lm & layer_bit(l) != 0 && lm & !layer_bit(l) != 0
                    })
                    .collect();
                spans.sort_by_key(|&s| (bd.spans[s as usize].bot - bd.spans[s as usize].top, s));
                let mut found_pairs = false;
                if self.dbg {
                    eprintln!("  esc E2 L{}: via sites P {} N {}, site pairs {}, spans {:?}", l, sp.len(), sn.len(), pairs.len(), spans);
                }
                for span in spans {
                    let sl = self.chk.board.spans[span as usize].layers() & sigl & !layer_bit(l);
                    // XSITE: the span's exact sites (the padstack and its legality depend on the span)
                    let xpairs;
                    let pairs: &[(f64, Pt, Pt)] = if self.xsite > 0 {
                        let (xp, xn) = (self.xsites(ai, bp, job.p, span, &sp), self.xsites(ai, bn, job.n, span, &sn));
                        xpairs = site_pairs(&xp, &xn);
                        if self.dbg {
                            eprintln!("  esc E2 span {} XSITE: sites P {} N {}, site pairs {}", span, xp.len(), xn.len(), xpairs.len());
                        }
                        &xpairs
                    } else {
                        &pairs
                    };
                    let mut kept: Vec<(f64, Vec<Pt>, Vec<Pt>, Pt, Pt)> = Vec::new();
                    for &(rk, vp, vn) in pairs {
                        if kept.len() >= ESC_SITE_PAIRS {
                            break;
                        }
                        // M3: a site inside a BGA region with a VIAMIN record takes that padstack
                        let added = self.site_pads(job, span, vp, vn);
                        if let Some((stp, stn)) = self.dogbone_try(jn, &gb, l, span, tp, tn, vp, vn, STUB_MAX) {
                            kept.push((rk, stp, stn, vp, vn));
                        } else {
                            for k in added {
                                self.via_pad.remove(&k);
                            }
                        }
                    }
                    if self.dbg {
                        let mut why_n: HashMap<String, usize> = HashMap::new();
                        if kept.is_empty() {
                            for &(_, vp, vn) in pairs.iter().take(40) {
                                *why_n.entry(self.dgb_why(jn, &gb, l, span, tp, tn, vp, vn)).or_default() += 1;
                            }
                        }
                        let mut w: Vec<(String, usize)> = why_n.into_iter().collect();
                        w.sort();
                        eprintln!("  esc E2 span {}: kept {} site pairs; refused {:?}", span, kept.len(), w);
                    }
                    if kept.is_empty() {
                        continue;
                    }
                    found_pairs = true;
                    for (rk, stp, stn, vp, vn) in kept {
                        // the stubs and vias in the checker while the escape is searched
                        let mut tmp: Vec<ItemId> = Vec::new();
                        for (is_p, pts) in [(true, &stp), (false, &stn)] {
                            let net = if is_p { job.p } else { job.n };
                            for w in pts.windows(2) {
                                if w[0] != w[1] {
                                    tmp.push(self.chk.add_segment(gb.pid(is_p), l, w[0], w[1], net, "-"));
                                }
                            }
                        }
                        tmp.extend(self.via_add(span, vp, job.p));
                        tmp.extend(self.via_add(span, vn, job.n));
                        self.seg_cache.clear();
                        self.via_cache.clear();
                        self.vleg_cache.borrow_mut().clear();
                        let mut found: Vec<(f64, Term, Term, Pieces, PVias)> = Vec::new();
                        for &l2 in &self.sig.clone() {
                            if sl & layer_bit(l2) == 0 || jn.geo[l2 as usize].is_none() {
                                continue;
                            }
                            let (ex, tr) = self.exits(job, jn, ai, l2, mid, far);
                            taper += tr;
                            if ex.is_empty() {
                                continue;
                            }
                            any_exit = true;
                            let vtp = Term { pt: vp, layers: layer_bit(l2), pad: None, arr: None, dir: None };
                            let vtn = Term { pt: vn, layers: layer_bit(l2), pad: None, arr: None, dir: None };
                            let src = self.ports(jn, &vtp, &vtn, self.keep_ports);
                            if src.is_empty() {
                                continue;
                            }
                            for (cost, ei, pieces, vias) in self.esc_search(jn, &src, &ex, pops, &mut capped) {
                                found.push((cost + rk, ex[ei].tp.clone(), ex[ei].tn.clone(), pieces, vias));
                            }
                        }
                        for id in tmp {
                            self.chk.remove(id);
                        }
                        self.seg_cache.clear();
                        self.via_cache.clear();
                        self.vleg_cache.borrow_mut().clear();
                        for (cost, xtp, xtn, pieces, vias) in found {
                            let mut pc: Pieces = vec![(true, l, stp.clone()), (false, l, stn.clone())];
                            pc.extend(pieces);
                            let mut vs: PVias = vec![(true, span, vp), (false, span, vn)];
                            vs.extend(vias);
                            match self.esc_check(job, jn, &pc, &vs, cap) {
                                Ok(n) => cands.push(Cand { rank: cost + dnn * n as f64, tp: xtp, tn: xtn, pieces: pc, vias: vs, spid: Vec::new() }),
                                Err(r) => {
                                    if self.dbg {
                                        eprintln!("  esc E2 span {}: candidate refused: {}", span, r);
                                    }
                                    why = r
                                }
                            }
                        }
                    }
                    break;
                }
                if cands.is_empty() && (why == "noexit" || why == "emit") {
                    why = if !found_pairs { "nosite" } else if !any_exit { "noexit" } else if capped { "pops" } else { "nopath" };
                }
            }
            if !any_exit && taper > 0 && why == "noexit" {
                why = "taper";
            }
            if let Some(best) = cands.into_iter().min_by(|a, b| a.rank.partial_cmp(&b.rank).unwrap()) {
                // SPLIT and GATE: the stub segments keep their profiles when escape_seg places them
                for (k, pid) in best.spid {
                    self.split_pid.insert(k, pid);
                }
                return Ok((best.tp, best.tn, best.pieces, best.vias, match stage {
                    1 => 'n',
                    3 => 's',
                    4 => 'g',
                    _ => 'v',
                }));
            }
        }
        Err(if why == "emit" { "nopath" } else { why })
    }

    /// Step 2 of the ladder: `escape_end` at each array end of the connection (deepest first, M9), then the class
    /// pair between the new terminals. The escapes' copper stays in the checker while the trunk is searched and is
    /// returned with it; its segments keep their region profiles at emission (`pid_over`). The letters of the two
    /// ends (`0` balls kept: no array end or not escaped, `n` E1, `v` E2, `s` E3, `g` GATE) go to `letters`.
    pub(super) fn escape_seg(&mut self, job: &PairJob, seg: &[(Term, Term); 2], pops: &mut usize, st: &mut PairStat, letters: &mut [char; 2]) -> Option<(Pieces, PVias, Vec<i64>)> {
        let te = Instant::now();
        let n_arr = job.segs.iter().flat_map(|s| s.iter()).filter(|t| t.0.arr.is_some() || t.1.arr.is_some()).count().max(1);
        let cap = job.rules.unc_max.map(|u| (0.9 * u as f64 - 1_000_000.0) / n_arr as f64).map(|c| c.max(1_000_000.0));
        let mut ends: Vec<(i64, usize, usize)> = Vec::new();
        for e in 0..2 {
            if let Some((ai, depth)) = self.arr_end(&seg[e].0, &seg[e].1) {
                ends.push((depth, e, ai));
            }
        }
        ends.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
        let mut s2 = seg.clone();
        let (mut pre_p, mut pre_v): (Pieces, PVias) = (Vec::new(), Vec::new());
        let mut tmp: Vec<ItemId> = Vec::new();
        // region-profile keys this call adds; taken back when the trunk fails, so no later emission inherits them
        let mut over: Vec<(NetId, LayerId, Pt, Pt)> = Vec::new();
        let max0 = self.max_pops;
        let mv0 = self.no_midvia;
        for &(depth, e, ai) in &ends {
            let jn = self.region_job(job, ai);
            let o = 1 - e;
            let far = Pt::new((s2[o].0.pt.x + s2[o].1.pt.x) / 2, (s2[o].0.pt.y + s2[o].1.pt.y) / 2);
            self.seg_cache.clear();
            self.via_cache.clear();
            self.vleg_cache.borrow_mut().clear();
            self.max_pops = ESC_POPS;
            self.no_midvia = true;
            self.win = Some(self.pe.as_ref().unwrap().arrs[ai].region);
            let (a, b) = (s2[e].0.clone(), s2[e].1.clone());
            let r = self.escape_end(job, &jn, ai, depth, &a, &b, far, cap, pops);
            self.win = None;
            self.max_pops = max0;
            self.no_midvia = mv0;
            self.seg_cache.clear();
            self.via_cache.clear();
            self.vleg_cache.borrow_mut().clear();
            match r {
                Ok((xp, xn, pc, vs, ch)) => {
                    letters[e] = ch;
                    s2[e] = (xp, xn);
                    for (is_p, l, pts) in &pc {
                        let g = jn.geo[*l as usize].unwrap();
                        let net = if *is_p { job.p } else { job.n };
                        let pid0 = g.pid(*is_p);
                        let cls_pid = job.geo[*l as usize].map(|x| x.pid(*is_p));
                        for w in pts.windows(2) {
                            if w[0] != w[1] {
                                // SPLIT: a stub segment's own profile (class or neck); else the region job's
                                let pid = if self.split_pid.is_empty() { pid0 } else { self.split_pid.get(&(net, *l, w[0], w[1])).copied().unwrap_or(pid0) };
                                tmp.push(self.chk.add_segment(pid, *l, w[0], w[1], net, "-"));
                                if cls_pid != Some(pid) && self.pid_over.insert((net, *l, w[0], w[1]), pid).is_none() {
                                    over.push((net, *l, w[0], w[1]));
                                }
                            }
                        }
                    }
                    for &(is_p, span, p) in &vs {
                        tmp.extend(self.via_add(span, p, if is_p { job.p } else { job.n }));
                    }
                    pre_p.extend(pc);
                    pre_v.extend(vs);
                }
                Err(why) => {
                    if self.dbg {
                        eprintln!("  esc end {} failed: {}", e, why);
                    }
                    letters[e] = '-';
                    if st.esc_fail.is_empty() {
                        st.esc_fail = why.to_string();
                    }
                    // PCBR_PAIR_ESC_LYR=1 (count-only): free layers at this end's gate as the escape fails
                    if self.lyr_on {
                        let f = self.gate_free_end(ai, a.pt, b.pt, job.p);
                        st.lyr = Some(st.lyr.map_or(f, |x| x.min(f)));
                    }
                }
            }
        }
        let made = !pre_p.is_empty();
        let r = if made {
            self.seg_cache.clear();
            self.via_cache.clear();
            self.vleg_cache.borrow_mut().clear();
            self.route_seg(job, &s2, pops).ok()
        } else {
            None
        };
        for id in tmp {
            self.chk.remove(id);
        }
        self.seg_cache.clear();
        self.via_cache.clear();
        self.vleg_cache.borrow_mut().clear();
        self.prof.esc_s += te.elapsed().as_secs_f64();
        if self.dbg {
            eprintln!("  esc seg: ends {:?}, letters {:?}, trunk {}", ends.iter().map(|e| (e.0, e.1)).collect::<Vec<_>>(), letters, if !made { "not tried" } else if r.is_some() { "routed" } else { "failed" });
        }
        if r.is_none() {
            for k in over {
                self.pid_over.remove(&k);
            }
        }
        let (p, v, s) = r?;
        // an end whose escape failed was routed from its balls by the trunk
        for c in letters.iter_mut() {
            if *c == '-' {
                *c = '0';
            }
        }
        let side_p = p.iter().zip(s.iter()).find(|(x, _)| x.0).map_or(1, |(_, &sd)| sd);
        let mut sides: Vec<i64> = pre_p.iter().map(|x| if x.0 { side_p } else { -side_p }).collect();
        let mut pieces = pre_p;
        pieces.extend(p);
        sides.extend(s);
        let mut vias = pre_v;
        vias.extend(v);
        Some((pieces, vias, sides))
    }

    /// `PCBR_PAIR_ESC_LYR=1` (count-only, design\ITEM12_DECISION.md item 6: layer shortage at the gate). The free
    /// layers at the gate of an array end whose escape just failed (balls `cp`, `cn` of array `ai`, net `p`), on the
    /// checker's copper at that moment. `escape_seg` calls it, and it only reads the checker.
    /// - The end is read at its shallower ball. The escape edge is its nearest pad-box edge (each such edge at a
    ///   corner), with outward normal n.
    /// - A pair-router layer is free when a straight single track of P's class is legal on it against every other
    ///   net's copper (static, routed and the pre-route).
    /// - The track runs from half a ball step beside the ball, along the edge on either side, to half a ball step
    ///   past the outer row, along n.
    /// - Its profile is the class rule's neck profile at the gate where it has one, else its opt profile.
    pub(super) fn gate_free_end(&self, ai: usize, cp: Pt, cn: Pt, p: NetId) -> usize {
        let b = &self.chk.board;
        let Some(pe) = self.pe.as_ref() else { return 0 };
        let ar = &pe.arrs[ai];
        let cls = b.nets[p as usize].cls;
        let c = if ar.depth(cp) <= ar.depth(cn) { cp } else { cn };
        let (bx, d) = (ar.pbox, ar.dnn);
        let edges = [(c.x - bx.x0, -1i64, 0i64), (bx.x1 - c.x, 1, 0), (c.y - bx.y0, 0, -1), (bx.y1 - c.y, 0, 1)];
        let m = edges.iter().map(|x| x.0).min().unwrap_or(0);
        let mut free = 0;
        for &l in &self.sig {
            let mut ok = false;
            for &(dist, nx, ny) in &edges {
                if ok || dist - m >= d / 4 {
                    continue;
                }
                // to half a ball step past the outer row
                let reach = dist + d / 2;
                for sg in [-1i64, 1] {
                    let a = Pt::new(c.x + ny.abs() * sg * d / 2, c.y + nx.abs() * sg * d / 2);
                    let e = Pt::new(a.x + nx * reach, a.y + ny * reach);
                    let Some(r) = b.track_rule(cls, l, &Shape::Capsule { a, b: a, r: 0 }) else { continue };
                    let pid = if r.pid_neck >= 0 { r.pid_neck } else { r.pid_opt };
                    if pid >= 0 && self.chk.legal_segment(pid as ProfId, l, a, e, p).is_empty() {
                        ok = true;
                        break;
                    }
                }
            }
            free += ok as usize;
        }
        free
    }
}
