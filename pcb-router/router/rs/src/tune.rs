//! S4 length tuning: length groups, accordion meanders (ARCH §3.4, A4, A11, A12). Owner: M6.
//!
//! Inputs: board.pcbr, a routes file (S3 output, or human copper in the M6 stand-alone harness) and a
//! `tune_groups.txt` written by `py\tune_prep.py` (the judge's length / skew rules per net, KiCad 9 matched-length
//! semantics). Lengths are always measured with `length::rule_lengths` (B's KiCad-exact engine), legality with the
//! checker; nothing here decides legality with floats.
//!
//! - `untune` (harness only): every meander of a group net is replaced by the shortest legal octilinear path in its own
//!   corridor (the convex hull of the replaced section), so the human copper becomes an untuned route.
//! - `tune`: per KiCad skew rule T = max member length; each member is tuned to max(L, T - tol/2) (A4), each length
//!   window to its lower edge + 0.1 mm; accordions with 45° chamfers on the net's straight octilinear segments,
//!   amplitude per period from exact legality queries, the last period trimmed so the target is met to a few nm.
//!   Coupled pairs: see `tune_pair`.
//! CLI (scratch driver until B wires `pcbr tune`): `cli(&["untune"|"tune"|"eval", ...])`.
use crate::astar::{Astar, Endpoint, Oracle, Spec};
use crate::board::{layer_bit, Board, LRule, LayerId, NetId, Profile};
use crate::check::{Checker, Conflict, RuleKind};
use crate::geom::{shape_ge, BBox, Pt, Shape};
use crate::index::{ItemId, RoutedGeom};
use crate::lattice::{Lattice, DIR_LEN};
use crate::length;
use crate::pair::{pair_rules, PairRules};
use crate::routes::{is_octilinear, Routes, Track, Via};
use crate::StageOpts;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::f64::consts::{PI, SQRT_2};
use std::fmt::Write as _;

/// Frozen stage entry (API.md). The groups file comes from `PCBR_TUNE_GROUPS`; the input routes are `opts.pre`.
pub fn run(chk: &mut Checker, opts: &StageOpts) -> Result<Routes, String> {
    let gp = std::env::var("PCBR_TUNE_GROUPS").map_err(|_| "tune: PCBR_TUNE_GROUPS not set (groups file of py\\tune_prep.py)".to_string())?;
    let rp = opts.pre.clone().ok_or("tune: needs the routes to tune as --pre")?;
    let groups = Groups::read(&gp)?;
    let routes = Routes::read(&rp)?;
    let mut w = Work::new(chk, &routes);
    let par = Params::default();
    let rep = tune(chk, &mut w, &groups, &par, opts.time_limit_s);
    let _ = rep;
    Ok(w.to_routes("tune"))
}

// ------------------------------------------------------------------------------------------------ groups file

#[derive(Clone, Debug)]
pub struct GRule {
    pub k: usize,
    /// 'L' length window, 'S' skew group
    pub fam: char,
    pub name: String,
    pub min: Option<i64>,
    pub max: Option<i64>,
    pub layers: u64,
    pub from_to: Option<(String, String)>,
    pub nets: Vec<NetId>,
}

#[derive(Clone, Debug)]
pub struct Group {
    pub id: String,
    pub kind: String,
    pub tol: i64,
    pub nets: Vec<NetId>,
}

#[derive(Clone, Debug, Default)]
pub struct NetP {
    pub spacing: i64,
    pub amp: i64,
    pub pat_added: i64,
    pub pad_mst: i64,
}

#[derive(Clone, Debug, Default)]
pub struct Groups {
    pub board: String,
    pub hash: String,
    pub dru: String,
    pub rules: Vec<GRule>,
    pub groups: Vec<Group>,
    pub netp: HashMap<NetId, NetP>,
    /// pad-to-die lengths per net: (footprint ref, pad number, nm); KiCad 9 adds them to the matched length
    pub die: HashMap<NetId, Vec<(String, String, i64)>>,
    /// item 11 step 4 (groups_first.py): each GROUP line's own index `gi` (field 1), in `groups` order
    pub gi: Vec<usize>,
    /// `GOPEN <gi> <n>`: the group has n open members (PCBR_RESERVE_ORDER=group sorts such groups last)
    pub gopen: HashMap<usize, i64>,
    /// `TFLOOR <gi> <nm>` (--open-policy complete): taken into the group's maximum T by the tuner
    pub tfloor: HashMap<usize, i64>,
}

/// PCBR_HUMAN_REF=1 (measurement only, as `pair::human_ref`): the groups file's human meander spacing and amplitude
/// (NETP fields 2 and 3) are used; otherwise they are taken as -1 whatever the file holds.
fn human_ref() -> bool {
    std::env::var("PCBR_HUMAN_REF").is_ok_and(|v| v == "1")
}

/// KiCad wildcard match (`*`, `?`), as fromTo patterns use them (`U3-*`).
fn wild(p: &[u8], s: &[u8]) -> bool {
    match (p.first(), s.first()) {
        (None, None) => true,
        (Some(b'*'), _) => wild(&p[1..], s) || (!s.is_empty() && wild(p, &s[1..])),
        (Some(b'?'), Some(_)) => wild(&p[1..], &s[1..]),
        (Some(a), Some(b)) if a == b => wild(&p[1..], &s[1..]),
        _ => false,
    }
}

impl Groups {
    /// Pad-to-die length a rule counts for `net`: every pad of the net for a whole-net rule, the pads matching the
    /// from / to patterns (`REF-PAD`) for a fromTo rule.
    pub fn die_of(&self, net: NetId, from_to: Option<&(String, String)>) -> f64 {
        let Some(v) = self.die.get(&net) else { return 0.0 };
        v.iter()
            .filter(|(r, p, _)| match from_to {
                None => true,
                Some((f, t)) => {
                    let id = format!("{}-{}", r, p);
                    wild(f.as_bytes(), id.as_bytes()) || wild(t.as_bytes(), id.as_bytes())
                }
            })
            .map(|x| x.2 as f64)
            .sum()
    }
}

fn opt_i(t: &str) -> Result<Option<i64>, String> {
    if t == "-" {
        Ok(None)
    } else {
        t.parse::<i64>().map(Some).map_err(|_| format!("bad integer {}", t))
    }
}

impl Groups {
    pub fn read(path: &str) -> Result<Groups, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
        let mut g = Groups::default();
        let mut end = false;
        for (ln, raw) in text.lines().enumerate() {
            let t: Vec<&str> = raw.split_ascii_whitespace().collect();
            if t.is_empty() || t[0].starts_with('#') {
                continue;
            }
            let bad = |m: &str| format!("{} line {}: {}", path, ln + 1, m);
            let int = |i: usize| -> Result<i64, String> { t.get(i).ok_or_else(|| bad("missing field"))?.parse::<i64>().map_err(|_| bad("bad integer")) };
            match t[0] {
                "TUNEGROUPS" => {}
                "BOARD" => {
                    g.board = crate::board::decode_str(t.get(1).unwrap_or(&"%"));
                    g.hash = t.get(2).unwrap_or(&"").to_string();
                }
                "DRU" => g.dru = t[1..].join(" "),
                "RULE" => {
                    let n = int(9)? as usize;
                    let nets: Result<Vec<NetId>, String> = (0..n).map(|i| int(10 + i).map(|x| x as NetId)).collect();
                    let mut nets = nets?;
                    nets.sort_unstable();
                    nets.dedup();
                    let lay = t.get(6).ok_or_else(|| bad("missing layers"))?;
                    let ft = match (t.get(7), t.get(8)) {
                        (Some(&f), Some(&to)) if f != "-" && to != "-" => Some((crate::board::decode_str(f), crate::board::decode_str(to))),
                        _ => None,
                    };
                    g.rules.push(GRule {
                        k: int(1)? as usize,
                        fam: t[2].chars().next().unwrap_or('?'),
                        name: crate::board::decode_str(t[3]),
                        min: opt_i(t[4]).map_err(|e| bad(&e))?,
                        max: opt_i(t[5]).map_err(|e| bad(&e))?,
                        layers: crate::routes::parse_layerset(lay).ok_or_else(|| bad("bad layer set"))?,
                        from_to: ft,
                        nets,
                    });
                }
                "GROUP" => {
                    let n = int(5)? as usize;
                    let nets: Result<Vec<NetId>, String> = (0..n).map(|i| int(6 + i).map(|x| x as NetId)).collect();
                    g.groups.push(Group { id: crate::board::decode_str(t[2]), kind: t[3].to_string(), tol: int(4)?, nets: nets? });
                    g.gi.push(t[1].parse::<usize>().unwrap_or(usize::MAX));
                }
                "GOPEN" | "TFLOOR" => {
                    // item 11 step 4 (groups_first.py writes them only under its switches)
                    if let (Some(a), Some(v)) = (t.get(1).and_then(|s| s.parse::<usize>().ok()), t.get(2).and_then(|s| s.parse::<i64>().ok())) {
                        if t[0] == "GOPEN" {
                            g.gopen.insert(a, v);
                        } else {
                            g.tfloor.insert(a, v);
                        }
                    }
                }
                "NETP" => {
                    // fields 2 and 3 of an assisted groups file are the human's meander spacing and amplitude
                    // (tune_prep.py without --own): they are read only under PCBR_HUMAN_REF=1, else the tuner's own
                    // constants apply (pitch max(2 clr, 3 w), amplitude 1 / 2 / 6 mm; TUNE_ROOM_DECISION.md §3)
                    let href = human_ref();
                    g.netp.insert(
                        int(1)? as NetId,
                        NetP { spacing: if href { int(2)? } else { -1 }, amp: if href { int(3)? } else { -1 }, pat_added: int(4)?, pad_mst: int(5)? },
                    );
                }
                "DIE" => {
                    let r = crate::board::decode_str(t.get(2).ok_or_else(|| bad("missing ref"))?);
                    let p = crate::board::decode_str(t.get(3).ok_or_else(|| bad("missing pad"))?);
                    g.die.entry(int(1)? as NetId).or_default().push((r, p, int(4)?));
                }
                "END" => end = true,
                _ => {}
            }
        }
        if !end {
            return Err(format!("{}: truncated (no END)", path));
        }
        Ok(g)
    }

    /// Member nets of every group (sorted).
    pub fn member_nets(&self) -> Vec<NetId> {
        let mut v: Vec<NetId> = self.groups.iter().flat_map(|g| g.nets.iter().copied()).chain(self.rules.iter().flat_map(|r| r.nets.iter().copied())).collect();
        v.sort_unstable();
        v.dedup();
        v
    }
}

// ------------------------------------------------------------------------------------------------ evaluation

/// One KiCad matched-length entry: the items of `net` that rule (fam, k) wins, summed (tracks, arcs, via heights).
#[derive(Clone, Debug)]
pub struct QVal {
    pub fam: char,
    pub k: usize,
    pub name: String,
    pub net: NetId,
    pub total: f64,
    pub min: Option<i64>,
    pub max: Option<i64>,
}

/// Per-rule verdicts of a set of QVals (KiCad `checkLengths` / `checkSkews`).
#[derive(Clone, Debug)]
pub struct RuleVerdict {
    pub fam: char,
    pub k: usize,
    pub name: String,
    pub nets: usize,
    pub bad: Vec<NetId>,
    /// skew: spread max - min; length: worst excess over the window (0 = inside)
    pub spread: f64,
    pub max: Option<i64>,
}

fn lrules_of(g: &Groups, fam: char) -> Vec<LRule> {
    g.rules
        .iter()
        .filter(|r| r.fam == fam)
        .map(|r| LRule {
            k: r.k,
            typ: "length".into(),
            layers: r.layers,
            min: if fam == 'L' { r.min } else { None },
            max: if fam == 'L' { r.max } else { None },
            opt: None,
            name: r.name.clone(),
            from_to: r.from_to.clone(),
            nets: r.nets.clone(),
        })
        .collect()
}

/// Every (rule, net) total of the groups file on `routes`, by B's `length::rule_lengths` (KiCad 9 from-to paths).
/// Pad-to-die lengths come with the board (`DIE`, ARCH A14, counted by length.rs); the groups file's DIE lines are
/// used only for a board file without them.
pub fn evaluate(board: &mut Board, routes: &Routes, g: &Groups) -> Vec<QVal> {
    let mut out = Vec::new();
    let board_die = board.pads.iter().any(|p| p.die != 0);
    for fam in ['L', 'S'] {
        let lr = lrules_of(g, fam);
        if lr.is_empty() {
            continue;
        }
        let saved = std::mem::replace(&mut board.lrules, lr);
        let res = length::rule_lengths(board, routes);
        board.lrules = saved;
        for r in res {
            let gr = g.rules.iter().find(|x| x.fam == fam && x.k == r.k);
            // the rule entry that holds this net (a skew rule is split per fromTo term)
            let gn = g.rules.iter().find(|x| x.fam == fam && x.k == r.k && x.nets.binary_search(&r.net).is_ok()).or(gr);
            let die = if board_die { 0.0 } else { g.die_of(r.net, gn.and_then(|x| x.from_to.as_ref())) };
            out.push(QVal {
                fam,
                k: r.k,
                name: r.name.clone(),
                net: r.net,
                total: r.total + die,
                min: gr.and_then(|x| x.min),
                max: gr.and_then(|x| x.max),
            });
        }
    }
    out
}

pub fn verdicts(q: &[QVal]) -> Vec<RuleVerdict> {
    let mut keys: Vec<(char, usize)> = q.iter().map(|x| (x.fam, x.k)).collect();
    keys.sort_unstable();
    keys.dedup();
    let mut out = Vec::new();
    for (fam, k) in keys {
        let m: Vec<&QVal> = q.iter().filter(|x| x.fam == fam && x.k == k).collect();
        let name = m[0].name.clone();
        let max = m[0].max;
        let mut bad = Vec::new();
        let spread;
        if fam == 'S' {
            let hi = m.iter().map(|x| x.total).fold(f64::MIN, f64::max);
            let lo = m.iter().map(|x| x.total).fold(f64::MAX, f64::min);
            spread = hi - lo;
            if let Some(mx) = max {
                for x in &m {
                    // KiCad: skew = KiROUND(total - maxLength); |skew| > max
                    if ((x.total - hi).round()).abs() > mx as f64 {
                        bad.push(x.net);
                    }
                }
            }
        } else {
            let mut worst = 0.0f64;
            for x in &m {
                let lo_bad = x.min.is_some_and(|mn| x.total < mn as f64);
                let hi_bad = !lo_bad && x.max.is_some_and(|mx| x.total > mx as f64);
                if lo_bad || hi_bad {
                    bad.push(x.net);
                }
                if let Some(mn) = x.min {
                    worst = worst.max(mn as f64 - x.total);
                }
                if let Some(mx) = x.max {
                    worst = worst.max(x.total - mx as f64);
                }
            }
            spread = worst;
        }
        out.push(RuleVerdict { fam, k, name, nets: m.len(), bad, spread, max });
    }
    out
}

// ------------------------------------------------------------------------------------------------ working copper

#[derive(Clone, Debug)]
struct CurT {
    t: Track,
    /// arc group index (human arcs: chords of one KiCad arc)
    arc: Option<usize>,
    id: ItemId,
    alive: bool,
    /// alive here but taken out of the checker's index for a while (pattern untune of interleaved meanders)
    lifted: bool,
    /// removed here but still in the checker's index (untune with the human copper kept as an obstacle)
    ghost: bool,
}

#[derive(Clone, Debug)]
struct ArcG {
    tracks: Vec<usize>,
    mid: Pt,
}

/// The routes being tuned: the input tracks (kept in order), the tracks added here, vias unchanged.
pub struct Work {
    cur: Vec<CurT>,
    arcs: Vec<ArcG>,
    vias: Vec<Via>,
    vflash: Vec<(usize, u64)>,
    by_net: HashMap<NetId, Vec<usize>>,
    source: u64,
    /// synthetic profiles (class, width) -> profile id, own clearance 0 (= a pid -1 track's floor)
    prof: HashMap<(u32, i64), u32>,
    #[allow(dead_code)]
    n_input: usize,
    /// when set, every replacement is logged: (net, removed tracks, added tracks, length saved)
    seclog: Option<Vec<(NetId, Vec<usize>, Vec<usize>, f64)>>,
    /// meander pieces that lie on their base track's line (they inherit the human copper's own conflicts)
    base_pieces: HashSet<usize>,
    /// untune: removed input copper stays in the checker (a shortcut may not take the room another net's removed
    /// copper had in the human's layout) until `clear_ghosts`
    pub ghost_mode: bool,
}

impl Work {
    /// Loads `routes` into the checker (no test) and keeps the bookkeeping.
    pub fn new(chk: &mut Checker, routes: &Routes) -> Work {
        let (ids_t, _ids_v) = chk.load_routes(routes);
        let mut cur: Vec<CurT> = routes.tracks.iter().zip(ids_t).map(|(t, id)| CurT { t: t.clone(), arc: None, id, alive: true, lifted: false, ghost: false }).collect();
        let mut arcs = Vec::new();
        for &(t0, n, m) in &routes.arcs {
            if n == 0 || t0 + n > cur.len() {
                continue;
            }
            let ai = arcs.len();
            for x in cur.iter_mut().skip(t0).take(n) {
                x.arc = Some(ai);
            }
            arcs.push(ArcG { tracks: (t0..t0 + n).collect(), mid: m });
        }
        let mut by_net: HashMap<NetId, Vec<usize>> = HashMap::new();
        for (i, c) in cur.iter().enumerate() {
            by_net.entry(c.t.net).or_default().push(i);
        }
        let n_input = cur.len();
        Work { cur, arcs, vias: routes.vias.clone(), vflash: routes.vflash.clone(), by_net, source: routes.source, prof: HashMap::new(), n_input, seclog: None, base_pieces: HashSet::new(), ghost_mode: false }
    }

    fn synth_profile(&mut self, chk: &mut Checker, net: NetId, width: i64) -> u32 {
        let cls = chk.board.nets[net as usize].cls;
        if let Some(&p) = self.prof.get(&(cls, width)) {
            return p;
        }
        let pid = chk.board.profiles.len() as u32;
        chk.board.profiles.push(Profile { cls, width, clr: 0 });
        self.prof.insert((cls, width), pid);
        pid
    }

    fn remove_track(&mut self, chk: &mut Checker, i: usize) {
        if self.cur[i].alive {
            if self.ghost_mode && i < self.n_input && !self.cur[i].lifted {
                self.cur[i].alive = false;
                self.cur[i].ghost = true;
                return;
            }
            if !self.cur[i].lifted {
                chk.remove(self.cur[i].id);
            }
            self.cur[i].alive = false;
            self.cur[i].lifted = false;
        }
    }

    /// Re-inserts track i into the checker exactly as it was loaded (pid, width, flags; clearance floor as load_routes).
    fn reinsert(&mut self, chk: &mut Checker, i: usize) {
        let mut r = Routes::new(self.source, "tune");
        r.tracks.push(self.cur[i].t.clone());
        let (ids, _) = chk.load_routes(&r);
        self.cur[i].id = ids[0];
    }

    /// Takes a live track out of the checker's index (it stays in the routes).
    fn lift(&mut self, chk: &mut Checker, i: usize) {
        if self.cur[i].alive && !self.cur[i].lifted {
            chk.remove(self.cur[i].id);
            self.cur[i].lifted = true;
        }
    }

    fn unlift(&mut self, chk: &mut Checker, i: usize) {
        if self.cur[i].alive && self.cur[i].lifted {
            self.reinsert(chk, i);
            self.cur[i].lifted = false;
        }
    }

    /// Brings a removed track back (roll-back of a replacement).
    fn revive(&mut self, chk: &mut Checker, i: usize) {
        if !self.cur[i].alive && self.cur[i].ghost {
            self.cur[i].ghost = false;
            self.cur[i].alive = true;
            self.cur[i].lifted = false;
            return;
        }
        if !self.cur[i].alive {
            self.reinsert(chk, i);
            self.cur[i].alive = true;
            self.cur[i].lifted = false;
        }
    }

    /// Adds an octilinear segment of `net` (width `width`) and returns its index. `tag` = provenance letter
    /// (U untune, M meander); a width that is not the net's router profile on that layer is written with pid -1 and
    /// flag H (judged with KiCad's DRC window, as the human copper it continues).
    fn add_track(&mut self, chk: &mut Checker, net: NetId, layer: LayerId, width: i64, a: Pt, b: Pt, tag: &str) -> usize {
        let sp = self.synth_profile(chk, net, width);
        let id = chk.add_segment(sp, layer, a, b, net, tag);
        // any-angle copper (a human base continued straight) is human-format copper too: pid -1, flag H
        let real = chk.board.default_profile(net, layer).filter(|&p| chk.board.profiles[p as usize].width == width && is_octilinear(a, b));
        let (pid, flags) = match real {
            Some(p) => (p as i32, tag.to_string()),
            None => (-1, format!("H{}", tag)),
        };
        let i = self.cur.len();
        self.cur.push(CurT { t: Track { net, layer, pid, width, flags, a, b }, arc: None, id, alive: true, lifted: false, ghost: false });
        self.by_net.entry(net).or_default().push(i);
        i
    }

    /// Takes the removed input copper kept as an obstacle out of the checker and ends ghost mode.
    pub fn clear_ghosts(&mut self, chk: &mut Checker) {
        for c in self.cur.iter_mut() {
            if c.ghost {
                chk.remove(c.id);
                c.ghost = false;
            }
        }
        self.ghost_mode = false;
    }

    fn tracks_of(&self, net: NetId) -> Vec<usize> {
        self.by_net.get(&net).map(|v| v.iter().copied().filter(|&i| self.cur[i].alive).collect()).unwrap_or_default()
    }

    pub fn to_routes(&self, stage: &str) -> Routes {
        let mut r = Routes::new(self.source, stage);
        let mut out_ix = vec![usize::MAX; self.cur.len()];
        for (i, c) in self.cur.iter().enumerate() {
            if c.alive {
                out_ix[i] = r.tracks.len();
                r.tracks.push(c.t.clone());
            }
        }
        for a in &self.arcs {
            if a.tracks.iter().all(|&t| self.cur[t].alive) {
                let t0 = out_ix[a.tracks[0]];
                if a.tracks.iter().enumerate().all(|(j, &t)| out_ix[t] == t0 + j) {
                    r.arcs.push((t0, a.tracks.len(), a.mid));
                }
            }
        }
        r.vias = self.vias.clone();
        r.vflash = self.vflash.clone();
        r
    }
}

// ------------------------------------------------------------------------------------------------ net topology

#[inline]
fn dist(a: Pt, b: Pt) -> f64 {
    length::seg_len(a, b)
}

#[inline]
fn ang(a: Pt, b: Pt) -> f64 {
    ((b.y - a.y) as f64).atan2((b.x - a.x) as f64)
}

#[inline]
fn norm_pi(mut a: f64) -> f64 {
    while a <= -PI {
        a += 2.0 * PI;
    }
    while a > PI {
        a -= 2.0 * PI;
    }
    a
}

/// One KiCad item of a chain: a straight track or a whole human arc, oriented along the chain.
#[derive(Clone, Debug)]
struct Item {
    tracks: Vec<usize>,
    a: Pt,
    b: Pt,
    len: f64,
    d0: f64,
    d1: f64,
    sweep: f64,
    width: i64,
    is_arc: bool,
}

impl Item {
    fn reversed(&self) -> Item {
        let mut t = self.tracks.clone();
        t.reverse();
        Item { tracks: t, a: self.b, b: self.a, len: self.len, d0: norm_pi(self.d1 + PI), d1: norm_pi(self.d0 + PI), sweep: -self.sweep, width: self.width, is_arc: self.is_arc }
    }
}

/// A maximal run of items on one layer through nodes of degree 2 that are neither a via centre nor inside a pad.
#[derive(Clone, Debug)]
struct Chain {
    layer: LayerId,
    items: Vec<Item>,
    pts: Vec<Pt>,
}

/// Items of `net` on `layer` (arcs grouped; an arc with a removed chord falls apart into its chords).
fn net_items(w: &Work, net: NetId, layer: LayerId) -> Vec<Item> {
    let mut out = Vec::new();
    let mut seen_arc: HashSet<usize> = HashSet::new();
    for i in w.tracks_of(net) {
        let c = &w.cur[i];
        if c.t.layer != layer {
            continue;
        }
        if let Some(ai) = c.arc {
            let ag = &w.arcs[ai];
            if ag.tracks.iter().all(|&t| w.cur[t].alive) {
                if !seen_arc.insert(ai) {
                    continue;
                }
                let ts = &ag.tracks;
                let first = &w.cur[ts[0]].t;
                let last = &w.cur[*ts.last().unwrap()].t;
                let mut sweep = 0.0;
                for j in 1..ts.len() {
                    let p = &w.cur[ts[j - 1]].t;
                    let q = &w.cur[ts[j]].t;
                    sweep += norm_pi(ang(q.a, q.b) - ang(p.a, p.b));
                }
                let len: f64 = ts.iter().map(|&t| dist(w.cur[t].t.a, w.cur[t].t.b)).sum();
                out.push(Item { tracks: ts.clone(), a: first.a, b: last.b, len, d0: ang(first.a, first.b), d1: ang(last.a, last.b), sweep, width: first.width, is_arc: true });
                continue;
            }
        }
        let t = &c.t;
        let d = ang(t.a, t.b);
        out.push(Item { tracks: vec![i], a: t.a, b: t.b, len: dist(t.a, t.b), d0: d, d1: d, sweep: 0.0, width: t.width, is_arc: false });
    }
    out
}

fn pad_contains(b: &Board, net: NetId, layer: LayerId, p: Pt) -> bool {
    let probe = Shape::Circle { c: p, r: 0 };
    b.net_pads.get(net as usize).is_some_and(|pads| {
        pads.iter().any(|&pid| {
            b.pads[pid as usize].cu.iter().any(|&sid| {
                let s = &b.statics[sid as usize];
                s.layers & layer_bit(layer) != 0 && !shape_ge(&probe, &s.shape, 1)
            })
        })
    })
}

fn via_at(b: &Board, w: &Work, net: NetId, layer: LayerId, p: Pt) -> bool {
    w.vias.iter().any(|v| v.net == net && v.p == p && {
        let s = &b.spans[v.span as usize];
        s.top <= layer && layer <= s.bot
    })
}

fn chains(b: &Board, w: &Work, net: NetId, layer: LayerId) -> Vec<Chain> {
    let items = net_items(w, net, layer);
    let mut at: HashMap<Pt, Vec<(usize, u8)>> = HashMap::new();
    for (i, it) in items.iter().enumerate() {
        at.entry(it.a).or_default().push((i, 0));
        at.entry(it.b).or_default().push((i, 1));
    }
    let mut term_cache: HashMap<Pt, bool> = HashMap::new();
    let mut is_term = |p: Pt| -> bool {
        *term_cache.entry(p).or_insert_with(|| at.get(&p).map_or(true, |v| v.len() != 2) || via_at(b, w, net, layer, p) || pad_contains(b, net, layer, p))
    };
    let mut used = vec![false; items.len()];
    let mut out = Vec::new();
    let starts: Vec<Pt> = {
        let mut v: Vec<Pt> = at.keys().copied().collect();
        v.sort_unstable();
        v
    };
    for s in starts {
        if !is_term(s) {
            continue;
        }
        let inc = at[&s].clone();
        for (i0, e0) in inc {
            if used[i0] {
                continue;
            }
            let mut ch = Chain { layer, items: Vec::new(), pts: vec![s] };
            let (mut i, mut e) = (i0, e0);
            loop {
                used[i] = true;
                let it = if e == 0 { items[i].clone() } else { items[i].reversed() };
                let nxt = it.b;
                ch.items.push(it);
                ch.pts.push(nxt);
                if is_term(nxt) {
                    break;
                }
                let v = &at[&nxt];
                let Some(&(j, ej)) = v.iter().find(|&&(j, _)| j != i || v.len() == 1) else { break };
                if used[j] {
                    break;
                }
                i = j;
                e = ej;
            }
            out.push(ch);
        }
    }
    out
}

/// Same-net copper of `net` on `layer` as shapes: (shape, track index or usize::MAX for vias / pads).
fn own_shapes(b: &Board, w: &Work, net: NetId, layer: LayerId) -> Vec<(Shape, usize)> {
    let mut v = Vec::new();
    for i in w.tracks_of(net) {
        let t = &w.cur[i].t;
        if t.layer == layer {
            v.push((Shape::Capsule { a: t.a, b: t.b, r: (t.width + 1) / 2 }, i));
        }
    }
    for via in &w.vias {
        if via.net != net {
            continue;
        }
        let s = &b.spans[via.span as usize];
        if s.top <= layer && layer <= s.bot {
            v.push((Shape::Circle { c: via.p, r: (via.dia + 1) / 2 }, usize::MAX));
        }
    }
    if let Some(pads) = b.net_pads.get(net as usize) {
        for &pid in pads {
            for &sid in &b.pads[pid as usize].cu {
                let s = &b.statics[sid as usize];
                if s.layers & layer_bit(layer) != 0 {
                    v.push((s.shape.clone(), usize::MAX - 1));
                }
            }
        }
    }
    v
}

/// No own-net shape (except the excluded tracks and anything touching the allowed points) within `gap` of `s`.
fn own_clear(own: &[(Shape, usize)], s: &Shape, gap: i64, skip: &HashSet<usize>, allow_pts: &[Pt], allow_r: i64) -> bool {
    let bb = s.bbox().inflate(gap + 1);
    for (o, tag) in own {
        if *tag < usize::MAX - 1 && skip.contains(tag) {
            continue;
        }
        if !o.bbox().overlaps(&bb) {
            continue;
        }
        if shape_ge(s, o, gap) {
            continue;
        }
        // an item within allow_r of one of the allowed points (the section's end points) is already connected there
        if allow_pts.iter().any(|&p| !shape_ge(&Shape::Circle { c: p, r: allow_r }, o, 1)) {
            continue;
        }
        return false;
    }
    true
}

/// Checker legality of one segment of `net` with the synthetic profile of its width. Width-window and layer-role
/// rule conflicts are dropped: the harness continues human copper at the human's width and layer.
fn seg_ok(chk: &Checker, pid: u32, layer: LayerId, a: Pt, b: Pt, net: NetId) -> bool {
    if a == b || !is_octilinear(a, b) {
        return false;
    }
    band_ok(chk, pid, layer, a, b, net) && chk.legal_segment(pid, layer, a, b, net).iter().all(|c| matches!(c, Conflict::Rule(RuleKind::Width) | Conflict::Rule(RuleKind::LayerRole)))
}

// ------------------------------------------------------------------------------------------------ meander reservations

/// A meander reservation (ARCH §3.3 with A11): room beside one straight track of a group member, sized from our own
/// deficit estimate. The other nets' untune shortcuts are routed around it (`reroute_around`), and the other nets'
/// meanders keep out of it until the member has had its first try in the tuner.
#[derive(Clone, Debug)]
pub struct Band {
    pub net: NetId,
    pub layer: LayerId,
    /// the room: a rectangle (polygon) beside the track
    pub s: Shape,
    /// clearance other nets' copper keeps from the room
    pub clr: i64,
}

thread_local! {
    static BANDS: std::cell::RefCell<Vec<Band>> = const { std::cell::RefCell::new(Vec::new()) };
}

fn set_bands(b: Vec<Band>) {
    BANDS.with(|x| *x.borrow_mut() = b);
}

/// The reservations of `net` are released (it is tuned; its meander copper is in the checker now).
fn release_bands(net: NetId) {
    BANDS.with(|x| x.borrow_mut().retain(|b| b.net != net));
}

/// A new piece of `net` keeps out of every other net's reservation.
fn band_ok(chk: &Checker, pid: u32, layer: LayerId, a: Pt, b: Pt, net: NetId) -> bool {
    BANDS.with(|x| {
        let bs = x.borrow();
        if bs.is_empty() {
            return true;
        }
        let r = (chk.board.profiles.get(pid as usize).map_or(0, |p| p.width) + 1) / 2;
        band_clear_in(&bs, layer, a, b, r, net)
    })
}

/// A capsule a–b of radius r of `net` on `layer` keeps out of the other nets' bands in `bs`.
fn band_clear_in(bs: &[Band], layer: LayerId, a: Pt, b: Pt, r: i64, net: NetId) -> bool {
    let cap = Shape::Capsule { a, b, r };
    let bb = cap.bbox();
    bs.iter().all(|x| x.net == net || x.layer != layer || !x.s.bbox().inflate(x.clr + 1).overlaps(&bb) || shape_ge(&cap, &x.s, x.clr))
}

/// Keeps the other nets' untune shortcuts out of the reservations (ARCH §3.3): every run of untuned items (flag U) of
/// a member that crosses another net's band is routed again around the bands (`route_around`), as the router routes a
/// base line around its own reservations. The extra length comes out of the net's own deficit (the net then needs that
/// much less tuning). When no such route exists the band yields: the shortcut stays (never the human's meander).
/// Returns (runs routed around, runs where the band yielded, extra length per net).
fn reroute_around(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, pairs: &HashSet<NetId>, bands: &[Band]) -> (usize, usize, HashMap<NetId, f64>) {
    let routes = w.to_routes("eval");
    let quants = build_quants(&mut chk.board, &routes, g, par);
    let (mut na, mut ny) = (0usize, 0usize);
    let mut extra: HashMap<NetId, f64> = HashMap::new();
    let nl = chk.board.layers.len() as LayerId;
    set_bands(bands.to_vec());
    for net in g.member_nets() {
        if pairs.contains(&net) || !bands.iter().any(|b| b.net != net) {
            continue;
        }
        let mut budget = quants.get(&net).map_or(0.0, |qs| qs.iter().map(|q| q.target - q.total).fold(0.0, f64::max)).max(0.0);
        for layer in 0..nl {
            if !bands.iter().any(|b| b.net != net && b.layer == layer) {
                continue;
            }
            let mut done: HashSet<usize> = HashSet::new();
            loop {
                // the first run of untuned items with a track (not yet tried) in another net's band
                let mut hit: Option<(Chain, usize, usize)> = None;
                'find: for ch in chains(&chk.board, w, net, layer) {
                    let isu = |it: &Item| it.tracks.iter().all(|&t| w.cur[t].t.flags.contains('U'));
                    let mut i = 0;
                    while i < ch.items.len() {
                        if !isu(&ch.items[i]) {
                            i += 1;
                            continue;
                        }
                        let mut j = i;
                        while j < ch.items.len() && isu(&ch.items[j]) {
                            j += 1;
                        }
                        let crosses = ch.items[i..j].iter().any(|it| {
                            it.tracks.iter().any(|&t| {
                                let tr = &w.cur[t].t;
                                !done.contains(&t) && !band_clear_in(bands, layer, tr.a, tr.b, (tr.width + 1) / 2, net)
                            })
                        });
                        if crosses {
                            hit = Some((ch.clone(), i, j));
                            break 'find;
                        }
                        i = j;
                    }
                }
                let Some((ch, i, j)) = hit else { break };
                let sec: Vec<&Item> = ch.items[i..j].iter().collect();
                let sec_tracks: HashSet<usize> = sec.iter().flat_map(|it| it.tracks.iter().copied()).collect();
                done.extend(sec_tracks.iter().copied());
                let width = sec.iter().max_by(|a, b| a.len.partial_cmp(&b.len).unwrap()).unwrap().width;
                let sec_len: f64 = sec.iter().map(|it| it.len).sum();
                let (pre, post) = chain_nbrs(&ch, i, j, width);
                let own = own_shapes(&chk.board, w, net, layer);
                let pid = w.synth_profile(chk, net, width);
                let mut win = BBox::of_seg(ch.pts[i], ch.pts[j]);
                for &t in &sec_tracks {
                    win = win.union(&BBox::of_seg(w.cur[t].t.a, w.cur[t].t.b));
                }
                let pitch = (width.max(50_000) / 5000) * 5000;
                let sk = (&sec_tracks, &pre[..], &post[..]);
                let p = route_around(chk, pid, layer, net, ch.pts[i], ch.pts[j], win.inflate(3_000_000), pitch, sec_len + budget, 60_000)
                    .filter(|p| path_fits(chk, net, &ch, i, j, &own, pid, width, p, sk));
                if debug_on() {
                    eprintln!("DEBUG reroute net {} L{} run {}..{} len {:.0} budget {:.0} -> {:?}", net, layer, i, j, sec_len, budget, p.as_ref().map(|p| plen(p).round()));
                }
                match p {
                    Some(p) => {
                        let add = plen(&p) - sec_len;
                        apply_section(chk, w, net, &ch, i, j, &p, width);
                        budget = (budget - add).max(0.0);
                        *extra.entry(net).or_insert(0.0) += add;
                        na += 1;
                    }
                    None => ny += 1,
                }
            }
        }
    }
    set_bands(Vec::new());
    (na, ny, extra)
}

fn read_bands(path: &str) -> Result<Vec<Band>, String> {
    let txt = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
    let mut out = Vec::new();
    for ln in txt.lines() {
        let t: Vec<&str> = ln.split_whitespace().collect();
        if t.first() != Some(&"BAND") || t.len() < 5 {
            continue;
        }
        let v: Vec<i64> = t[1..].iter().filter_map(|s| s.parse().ok()).collect();
        let np = v.get(3).copied().unwrap_or(0) as usize;
        if v.len() != 4 + 2 * np || np < 3 {
            return Err(format!("{}: bad line {}", path, ln));
        }
        let pts: Vec<Pt> = (0..np).map(|k| Pt::new(v[4 + 2 * k], v[5 + 2 * k])).collect();
        out.push(Band { net: v[0] as NetId, layer: v[1] as LayerId, s: Shape::Poly { pts, r: 0 }, clr: v[2] });
    }
    Ok(out)
}

/// Places the reservations on the untuned layout in `w` (ARCH §3.3, A11; K6's room model):
/// - per member net (pairs excluded), the deficit δ_i = the tuner's target − its length now (A13 targets), and the area
///   A_i = δ_i·a_i, a_i = 1.3·q_i/2, q_i = 2·(w_i + s_m,i), s_m,i the net's meander pitch (the class's tuning-pattern
///   spacing where the board has patterns, else max(2·clearance, 3·w));
/// - the room beside each straight track of the net, each side, as tall as is free (up to 2 mm): free of the board's
///   fixed copper and of the other nets' copper, except the shortcuts untune made for group members (those are routed
///   again around the reservations, as S3 routes around S2's), and of the reservations placed before;
/// - largest deficit first; per net the roomiest sites first, until A_i is placed. Returns the bands and, per net,
///   (δ_i, A_i, placed area).
fn plan_reservations(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, pairs: &HashSet<NetId>) -> (Vec<Band>, Vec<(NetId, f64, f64, f64)>) {
    let members: HashSet<NetId> = g.member_nets().into_iter().collect();
    let movable: HashSet<ItemId> = w.cur.iter().filter(|c| c.alive && c.t.flags.contains('U') && members.contains(&c.t.net)).map(|c| c.id).collect();
    let (bands, stat, _) = plan_reservations_with(chk, w, g, par, pairs, &movable, None);
    (bands, stat)
}

/// Item 11 step 4, `PCBR_RESERVE_ORDER=group` (ITEM11_B.md A2; default `deficit`, unchanged).
fn reserve_order_group() -> bool {
    std::env::var("PCBR_RESERVE_ORDER").is_ok_and(|v| v == "group")
}

/// The band area a net wants (plan_reservations_with's A_i, computed the same way): need × 1.3 q / 2 on its longest
/// octilinear track's width and clearance; None if it has no octilinear track (it then gets no band).
fn band_area(chk: &Checker, w: &Work, g: &Groups, net: NetId, need: f64) -> Option<f64> {
    let tr_all: Vec<usize> = w.tracks_of(net).into_iter().filter(|&t| w.cur[t].alive && w.cur[t].arc.is_none() && is_octilinear(w.cur[t].t.a, w.cur[t].t.b)).collect();
    let &tw = tr_all.iter().max_by(|&&x, &&y| dist(w.cur[x].t.a, w.cur[x].t.b).partial_cmp(&dist(w.cur[y].t.a, w.cur[y].t.b)).unwrap())?;
    let wd = w.cur[tw].t.width;
    let cls = chk.board.nets[net as usize].cls;
    let clr = chk.board.track_rule(cls, w.cur[tw].t.layer, &Shape::Capsule { a: w.cur[tw].t.a, b: w.cur[tw].t.b, r: (wd + 1) / 2 }).map_or(wd, |r| r.clr);
    let np = g.netp.get(&net).cloned().unwrap_or_default();
    let s_m = if np.spacing > 0 { np.spacing.max(2 * wd) } else { (2 * clr).max(3 * wd) };
    let q = 2 * (wd + s_m);
    Some(need * (1.3 * q as f64 / 2.0))
}

/// `plan_reservations` with the movable set given (copper a band may cover: today the members' untune shortcuts;
/// `pcbr tune reserve`, M6-2: every member track and via that is not fixed). Also returns per band its keep-out
/// (`band_kout`).
fn plan_reservations_with(
    chk: &mut Checker,
    w: &mut Work,
    g: &Groups,
    par: &Params,
    pairs: &HashSet<NetId>,
    movable: &HashSet<ItemId>,
    short: Option<&HashMap<NetId, f64>>,
) -> (Vec<Band>, Vec<(NetId, f64, f64, f64)>, Vec<Vec<Pt>>) {
    let routes = w.to_routes("eval");
    let quants = build_quants(&mut chk.board, &routes, g, par);
    let mut kouts: Vec<Vec<Pt>> = Vec::new();
    let mut need: Vec<(NetId, f64)> = quants
        .iter()
        .filter(|(n, _)| !pairs.contains(n))
        .map(|(n, qs)| (*n, qs.iter().map(|q| q.target - q.total).fold(0.0, f64::max)))
        .filter(|x| x.1 > 300_000.0)
        .collect();
    // item 11 step 4, claim rule (`reserve --short`, PCBR_TUNE_CLAIM=1; ITEM11_A.md A1 level 1): only the nets the
    // last S4 left short own bands, each sized from its listed residual; a net S4 served owns nothing
    if let Some(sh) = short {
        need.retain(|x| sh.contains_key(&x.0));
    }
    let area_need = |net: NetId, d: f64| -> f64 { short.and_then(|s| s.get(&net).copied()).unwrap_or(d) };
    need.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(a.0.cmp(&b.0)));
    if reserve_order_group() {
        // PCBR_RESERVE_ORDER=group (ITEM11_B.md A2): sites go by group. Key (GOPEN > 0, D_g, group, -d, net): groups
        // without open members first, then the smaller summed area D_g the group still wants; inside a group the
        // largest deficit first, as before. A net in no group comes last.
        let gix: HashMap<NetId, usize> = need.iter().filter_map(|&(n, _)| g.groups.iter().position(|x| x.nets.contains(&n)).map(|i| (n, i))).collect();
        let mut dg: HashMap<usize, f64> = HashMap::new();
        for &(n, d) in &need {
            if let Some(&i) = gix.get(&n) {
                *dg.entry(i).or_insert(0.0) += band_area(chk, w, g, n, area_need(n, d)).unwrap_or(0.0);
            }
        }
        let key = |n: NetId| -> (bool, f64, usize) {
            match gix.get(&n) {
                Some(&i) => (g.gi.get(i).and_then(|x| g.gopen.get(x)).is_some_and(|&v| v > 0), dg.get(&i).copied().unwrap_or(0.0), i),
                None => (true, f64::MAX, usize::MAX),
            }
        };
        need.sort_by(|a, b| {
            let (ka, kb) = (key(a.0), key(b.0));
            ka.0.cmp(&kb.0).then(ka.1.partial_cmp(&kb.1).unwrap()).then(ka.2.cmp(&kb.2)).then(b.1.partial_cmp(&a.1).unwrap()).then(a.0.cmp(&b.0))
        });
    }
    let mut bands: Vec<Band> = Vec::new();
    let mut stat = Vec::new();
    const HMAX: i64 = 2_000_000;
    const HQ: i64 = 50_000;
    for (net, d) in need {
        let tr_all: Vec<usize> = w.tracks_of(net).into_iter().filter(|&t| w.cur[t].alive && w.cur[t].arc.is_none() && is_octilinear(w.cur[t].t.a, w.cur[t].t.b)).collect();
        let Some(&tw) = tr_all.iter().max_by(|&&x, &&y| dist(w.cur[x].t.a, w.cur[x].t.b).partial_cmp(&dist(w.cur[y].t.a, w.cur[y].t.b)).unwrap()) else {
            continue;
        };
        let wd = w.cur[tw].t.width;
        let cls = chk.board.nets[net as usize].cls;
        let clr = chk.board.track_rule(cls, w.cur[tw].t.layer, &Shape::Capsule { a: w.cur[tw].t.a, b: w.cur[tw].t.b, r: (wd + 1) / 2 }).map_or(wd, |r| r.clr);
        let np = g.netp.get(&net).cloned().unwrap_or_default();
        let s_m = if np.spacing > 0 { np.spacing.max(2 * wd) } else { (2 * clr).max(3 * wd) };
        let q = 2 * (wd + s_m);
        let a_i = 1.3 * q as f64 / 2.0;
        let area = area_need(net, d) * a_i;
        let hmin = ((3 * wd).max(250_000) + HQ - 1) / HQ * HQ;
        // candidate sites: (capacity, track, side, height)
        let mut sites: Vec<(f64, usize, i32, i64)> = Vec::new();
        for &t in &tr_all {
            let tr = w.cur[t].t.clone();
            // as short as the relaxed tuner takes (one bump: 2 w + 4 w)
            if dist(tr.a, tr.b) < (6 * wd) as f64 {
                continue;
            }
            let Some((_, n)) = dir_of(tr.a, tr.b) else { continue };
            for side in [-1i32, 1] {
                let ok = |chk: &mut Checker, w: &mut Work, h: i64| -> bool {
                    let Some((s, probes)) = band_rect(&tr, side, h, 0, n) else { return false };
                    if bands.iter().any(|x| x.layer == tr.layer && !shape_ge(&s, &x.s, x.clr.max(clr))) {
                        return false;
                    }
                    probes.iter().all(|&(a, b, pw)| {
                        let pid = w.synth_profile(chk, net, pw);
                        chk.legal_segment(pid, tr.layer, a, b, net).iter().all(|c| match c {
                            Conflict::Rule(k) => !matches!(k, RuleKind::OutsideBoard),
                            Conflict::Routed(id, _) => movable.contains(id),
                            Conflict::Static(..) => false,
                        })
                    })
                };
                if !ok(chk, w, hmin) {
                    if debug_net() == Some(net) {
                        let mut why: Vec<String> = Vec::new();
                        if let Some((s, probes)) = band_rect(&tr, side, hmin, 0, n) {
                            // the reasons `ok` rejects on: an earlier band in the way, then the conflicts it does not
                            // tolerate (a rule other than OutsideBoard is tolerated, so is movable routed copper)
                            for x in bands.iter().filter(|x| x.layer == tr.layer && !shape_ge(&s, &x.s, x.clr.max(clr))) {
                                why.push(format!("band of net {}", x.net));
                            }
                            for &(a, b, pw) in &probes {
                                let pid = w.synth_profile(chk, net, pw);
                                for c in chk
                                    .legal_segment(pid, tr.layer, a, b, net)
                                    .iter()
                                    .filter(|c| match c {
                                        Conflict::Routed(id, _) => !movable.contains(id),
                                        Conflict::Rule(k) => matches!(k, RuleKind::OutsideBoard),
                                        Conflict::Static(..) => true,
                                    })
                                    .take(3)
                                {
                                    why.push(match c {
                                        Conflict::Routed(id, _) => match w.cur.iter().position(|x| x.id == *id) {
                                            Some(i) => format!("T{} net {} {}", i, w.cur[i].t.net, w.cur[i].t.flags),
                                            None => format!("{:?}", c),
                                        },
                                        _ => format!("{:?}", c),
                                    });
                                }
                            }
                        }
                        eprintln!("DEBUG reserve net {} track {} {:?}-{:?} side {} hmin {}: {:?}", net, t, tr.a, tr.b, side, hmin, why);
                    }
                    continue;
                }
                let h = if ok(chk, w, HMAX) {
                    HMAX
                } else {
                    let (mut lo, mut hi) = (hmin / HQ, HMAX / HQ);
                    while hi - lo > 1 {
                        let mid = (lo + hi) / 2;
                        if ok(chk, w, mid * HQ) {
                            lo = mid;
                        } else {
                            hi = mid;
                        }
                    }
                    lo * HQ
                };
                let span = n as f64 * if w.cur[t].t.a.x != w.cur[t].t.b.x && w.cur[t].t.a.y != w.cur[t].t.b.y { SQRT_2 } else { 1.0 };
                sites.push((span * h as f64, t, side, h));
            }
        }
        sites.sort_by(|x, y| y.0.partial_cmp(&x.0).unwrap().then(x.1.cmp(&y.1)).then(x.2.cmp(&y.2)));
        let mut rem = area;
        let mut placed = 0.0;
        for (cap, t, side, h) in sites {
            if rem <= 0.0 {
                break;
            }
            let tr = w.cur[t].t.clone();
            let Some((db, n)) = dir_of(tr.a, tr.b) else { continue };
            let ul = if db % 2 == 1 { SQRT_2 } else { 1.0 };
            // centred on the track, as long as the remaining area needs (at least two meander periods)
            let len = (rem / h as f64).max((2 * q) as f64).min(cap / h as f64);
            let cut = (((cap / h as f64 - len) / 2.0) / ul).floor().max(0.0) as i64;
            let Some((s, _)) = band_rect(&tr, side, h, cut, n - cut) else { continue };
            // a band of this net on the other side or an adjacent track may overlap it: the room is shared
            if bands.iter().any(|x| x.layer == tr.layer && x.net != net && !shape_ge(&s, &x.s, x.clr.max(clr))) {
                continue;
            }
            let got = len * h as f64;
            if debug_net() == Some(net) {
                eprintln!("DEBUG reserve net {} track {} side {} h {} band {:?}", net, t, side, h, s);
            }
            kouts.push(band_kout(&tr, side, h, cut, n - cut, clr).unwrap_or_default());
            bands.push(Band { net, layer: tr.layer, s, clr });
            rem -= got;
            placed += got;
        }
        if debug_on() {
            eprintln!("DEBUG reserve net {} need {:.0} q {} area {:.0} placed {:.0}", net, d, q, area, placed);
        }
        stat.push((net, d, area, placed));
    }
    (bands, stat, kouts)
}

/// The keep-out form of a band (M6-2, CROSS_TUNE_ROOM_A_on_B.md 2.2): `band_rect`'s rectangle grown by `clr` on the
/// far side and at both ends, not on the track side (keep-outs are tested at clearance 0, so the grown rectangle keeps
/// a crosser's copper `clr` off the band).
fn band_kout(tr: &Track, side: i32, h: i64, s0: i64, s1: i64, clr: i64) -> Option<Vec<Pt>> {
    let (db, n) = dir_of(tr.a, tr.b)?;
    let ul = if db % 2 == 1 { SQRT_2 } else { 1.0 };
    let perp = (db as i32 + 2 * side + 8) as usize % 8;
    let st = |x: f64| (x / ul).ceil() as i64;
    let e = st(tr.width as f64);
    let (s0, s1) = (s0.max(e), s1.min(n - e));
    let o0 = st((tr.width / 2 + 1) as f64);
    let o1 = ((tr.width / 2 + h) as f64 / ul).floor() as i64;
    let gr = st(clr as f64);
    let c = |s: i64, o: i64| step(step(tr.a, db, s), perp, o);
    let mut pts = vec![c(s0 - gr, o0), c(s1 + gr, o0), c(s1 + gr, o1 + gr), c(s0 - gr, o1 + gr)];
    let area2: i128 = (0..4).map(|k| (pts[k].x as i128) * (pts[(k + 1) % 4].y as i128) - (pts[(k + 1) % 4].x as i128) * (pts[k].y as i128)).sum();
    if area2 < 0 {
        pts.reverse();
    }
    Some(pts)
}

/// M6 T-M6-1 diagnostic (E's request 11-15, `pcbr tune access`): S3's pin access at the given pins with the routes
/// (fixed copper) loaded, as detail.rs `build_access` / `seg_eval` compute it (read from that file, not shared code):
/// lattice nodes within ACCESS_REACH = 3 pitches of the pad copper on its connection layer; a node inside the copper
/// (1 µm margin; circles exact, other shapes by their box) is free access, any other node is reached by a dogleg from
/// the pad centre that must be statically legal with the default or the neck profile. For each candidate the first
/// moves (8 directions, one pitch) as `seg_eval` takes them: the default profile when statically legal (then its
/// routed conflicts decide, `fix<n>`), the neck only when the default is statically illegal. Also, per move, what
/// the neck alone would give. SNAP: the nearest node on the layer where a disc of the neck (else default) half width
/// has no static, routed or outside-board conflict.
/// `pcbr tune lanes` (item 11 step 2, ITEM11_A.md design B1). Request lines, in order:
/// `LANEQ <pid> <net> <layer> <x> <y> <dx> <dy> <width> <len>` (nm; (dx, dy) the outward direction, any length).
/// Per line: the longest prefix of the straight lane from (x, y), in lattice-pitch steps (Lattice::for_board) from
/// `len` down to 0, for which `legal_segment` (profile `synth_profile(net, width)`) reports no conflict of any kind
/// (static, rule, routed). An accepted lane is loaded into the checker before the next line. Output, one per line:
/// `LANE <pid> <net> <layer> <x0> <y0> <x1> <y1> <width> <full|short|none>` ((x1, y1) = (x0, y0) for none).
/// Returns (report, requests, full, short, none).
fn lanes_cmd(chk: &mut Checker, routes: &Routes, txt: &str) -> (String, usize, usize, usize, usize) {
    let pitch = Lattice::for_board(&chk.board).pitch.max(1);
    let mut w = Work::new(chk, routes);
    let mut s = String::new();
    let _ = writeln!(s, "LANEPITCH {}", pitch);
    let (mut n, mut full, mut short, mut none) = (0usize, 0usize, 0usize, 0usize);
    for ln in txt.lines() {
        let t: Vec<&str> = ln.split_whitespace().collect();
        if t.first() != Some(&"LANEQ") || t.len() < 10 {
            continue;
        }
        let v: Vec<i64> = t[1..10].iter().map(|x| x.parse::<i64>().unwrap_or(i64::MIN)).collect();
        if v.iter().any(|&x| x == i64::MIN) || v[2] < 0 || v[2] as usize >= chk.board.layers.len() || v[1] < 0 || v[1] as usize >= chk.board.nets.len() {
            continue;
        }
        n += 1;
        let (pid, net, layer, a) = (v[0], v[1] as NetId, v[2] as LayerId, Pt { x: v[3], y: v[4] });
        let (dx, dy, width, len) = (v[5] as f64, v[6] as f64, v[7], v[8]);
        let norm = (dx * dx + dy * dy).sqrt();
        let mut got = 0i64;
        let mut b = a;
        if norm > 0.0 && width > 0 {
            let sp = w.synth_profile(chk, net, width);
            let mut l = len;
            while l > 0 {
                let e = Pt { x: a.x + (dx * l as f64 / norm).round() as i64, y: a.y + (dy * l as f64 / norm).round() as i64 };
                if chk.legal_segment(sp, layer, a, e, net).is_empty() {
                    got = l;
                    b = e;
                    break;
                }
                l -= pitch;
            }
        }
        let kind = if got <= 0 {
            none += 1;
            "none"
        } else if got >= len {
            full += 1;
            "full"
        } else {
            short += 1;
            "short"
        };
        if got > 0 {
            w.add_track(chk, net, layer, width, a, b, "L");
        }
        let _ = writeln!(s, "LANE {} {} {} {} {} {} {} {} {}", pid, net, layer, a.x, a.y, b.x, b.y, width, kind);
    }
    (s, n, full, short, none)
}

fn access_diag(chk: &Checker, pins: &[(NetId, u32)]) -> String {
    let b = &chk.board;
    let lat = Lattice::for_board(b);
    let p = lat.pitch;
    let mut s = String::new();
    let _ = writeln!(s, "LATTICE origin {} {} pitch {} nx {} ny {}", lat.origin.x, lat.origin.y, p, lat.nx, lat.ny);
    let verdict = |cs: &[Conflict]| -> (bool, usize) {
        let mut st = false;
        let mut rt = 0usize;
        for c in cs {
            match c {
                Conflict::Static(..) => st = true,
                Conflict::Rule(k) => {
                    if matches!(k, RuleKind::OutsideBoard) {
                        st = true
                    }
                }
                Conflict::Routed(..) => rt += 1,
            }
        }
        (st, rt)
    };
    for &(net, pid) in pins {
        let pad = &b.pads[pid as usize];
        let cls = b.nets[net as usize].cls;
        for l in 0..b.layers.len() as LayerId {
            if crate::opt::topo::conn_layers(pad) & layer_bit(l) == 0 {
                continue;
            }
            let prof = b.default_profile(net, l);
            let mut neck = None;
            for &i in &b.track_rules_of[cls as usize] {
                let r = &b.track_rules[i];
                if r.layers & layer_bit(l) != 0 && r.pid_neck >= 0 && Some(r.pid_neck as u32) != prof {
                    neck = Some(r.pid_neck as u32);
                }
            }
            let shapes: Vec<&Shape> = pad.cu.iter().map(|&x| &b.statics[x as usize]).filter(|x| x.layers & layer_bit(l) != 0).map(|x| &x.shape).collect();
            if shapes.is_empty() {
                continue;
            }
            let mut bb = BBox::EMPTY;
            for x in &shapes {
                bb = bb.union(&x.bbox());
            }
            let ins = |q: Pt| {
                shapes.iter().any(|x| match x {
                    Shape::Circle { c, r } => dist(*c, q) <= (*r - 1000) as f64,
                    _ => q.x >= x.bbox().x0 + 1000 && q.x <= x.bbox().x1 - 1000 && q.y >= x.bbox().y0 + 1000 && q.y <= x.bbox().y1 - 1000,
                })
            };
            let c = pad.pos;
            let c_in = ins(c);
            let reach = 3 * p;
            let ix0 = lat.floor_ix(bb.x0 - reach).max(0);
            let iy0 = lat.floor_iy(bb.y0 - reach).max(0);
            let ix1 = (lat.floor_ix(bb.x1 + reach) + 1).min(lat.nx as i64 - 1);
            let iy1 = (lat.floor_iy(bb.y1 + reach) + 1).min(lat.ny as i64 - 1);
            let wp = prof.map(|x| b.profiles[x as usize].width).unwrap_or(0);
            let wn = neck.map(|x| b.profiles[x as usize].width).unwrap_or(0);
            let _ = writeln!(s, "PIN net {} {} pid {} L{} at {} {} on_lattice {} prof {:?} w {} neck {:?} w {} c_in {}", net, b.nets[net as usize].name.replace(' ', "%20"), pid, l, c.x, c.y, lat.on_lattice(c), prof, wp, neck, wn, c_in);
            let (mut n_cand, mut n_access, mut n_move_p, mut n_move_n) = (0, 0, 0, 0);
            let mut snap: Option<(f64, Pt)> = None;
            for iy in iy0..=iy1 {
                for ix in ix0..=ix1 {
                    let q = lat.pos(ix as u32, iy as u32);
                    n_cand += 1;
                    // SNAP: a legal disc at q
                    if let Some(pf) = neck.or(prof) {
                        let (st, rt) = verdict(&chk.legal_segment(pf, l, q, q, net));
                        if !st && rt == 0 {
                            let d = dist(q, c);
                            if snap.map_or(true, |x| d < x.0) {
                                snap = Some((d, q));
                            }
                        }
                    }
                    let kind;
                    let mut acc_prof: Vec<String> = Vec::new();
                    if ins(q) {
                        kind = "in";
                        acc_prof.push("free".into());
                    } else if c_in {
                        kind = "dogleg";
                        for (tag, pf) in [("P", prof), ("N", neck)] {
                            let Some(pf) = pf else { continue };
                            for df in [false, true] {
                                let segs = crate::detail::dogleg(c, q, df);
                                if segs.is_empty() {
                                    continue;
                                }
                                let st_ok = segs.iter().all(|&(a, bq)| chk.segment_static_ok(pf, l, a, bq, net));
                                let rt: usize = segs.iter().map(|&(a, bq)| verdict(&chk.legal_segment(pf, l, a, bq, net)).1).sum();
                                acc_prof.push(format!("{}{}:{}{}", tag, if df { "d" } else { "s" }, if st_ok { "ok" } else { "static" }, if rt > 0 { format!("/fix{}", rt) } else { String::new() }));
                            }
                        }
                        if !acc_prof.iter().any(|x| x.contains(":ok")) {
                            continue;
                        }
                    } else {
                        continue;
                    }
                    n_access += 1;
                    let mut mv: Vec<String> = Vec::new();
                    let mut any_p = false;
                    let mut any_n = false;
                    for (k, &(dx, dy)) in DIRS.iter().enumerate() {
                        let q2 = Pt::new(q.x + dx * p, q.y + dy * p);
                        let s3 = match prof {
                            Some(pf) if chk.segment_static_ok(pf, l, q, q2, net) => {
                                let (_, rt) = verdict(&chk.legal_segment(pf, l, q, q2, net));
                                if rt == 0 {
                                    any_p = true;
                                    "P".to_string()
                                } else {
                                    format!("Pfix{}", rt)
                                }
                            }
                            _ => match neck {
                                Some(nf) if chk.segment_static_ok(nf, l, q, q2, net) => {
                                    let (_, rt) = verdict(&chk.legal_segment(nf, l, q, q2, net));
                                    if rt == 0 {
                                        any_p = true;
                                        "N".to_string()
                                    } else {
                                        format!("Nfix{}", rt)
                                    }
                                }
                                _ => "x".to_string(),
                            },
                        };
                        let nk = match neck {
                            Some(nf) if chk.segment_static_ok(nf, l, q, q2, net) => {
                                let (_, rt) = verdict(&chk.legal_segment(nf, l, q, q2, net));
                                if rt == 0 {
                                    any_n = true;
                                    "n".to_string()
                                } else {
                                    format!("nfix{}", rt)
                                }
                            }
                            _ => "x".to_string(),
                        };
                        mv.push(format!("k{}={}|{}", k, s3, nk));
                    }
                    if any_p {
                        n_move_p += 1;
                    }
                    if any_n {
                        n_move_n += 1;
                    }
                    let _ = writeln!(s, "ACC net {} pid {} L{} node {} {} d_um {:.0} {} [{}] moves {}", net, pid, l, q.x, q.y, dist(q, c) * 1e-3, kind, acc_prof.join(","), mv.join(" "));
                }
            }
            let _ = writeln!(
                s,
                "PINSUM net {} pid {} L{} nodes {} access {} with_s3_move {} with_neck_move {} snap {}",
                net,
                pid,
                l,
                n_cand,
                n_access,
                n_move_p,
                n_move_n,
                snap.map_or("-".into(), |(d, q)| format!("{} {} d_um {:.0}", q.x, q.y, d * 1e-3))
            );
        }
    }
    s
}

/// `pcbr tune reserve` (M6-2): bands for the members under their target on the routes as given, every member track
/// and via that is not fixed (flag F / H, or in `fixed`) movable. Returns the bands file text: `BAND` and `RES` as
/// untune's `--reserve-out`, `XING <band> <net>` for each member with movable copper inside another member's band,
/// `KOUT <band> <layer> <n> <x y>...` (the band's keep-out, `band_kout`).
fn reserve_cmd(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, fixed: &HashSet<(NetId, LayerId, Pt, Pt)>, short: Option<&HashMap<NetId, f64>>) -> (String, usize, usize) {
    let pairs: HashSet<NetId> = chk.board.diff_pairs.iter().flat_map(|&(p, n)| [p, n]).collect();
    let members: HashSet<NetId> = g.member_nets().into_iter().collect();
    let nl = chk.board.layers.len();
    let movable: HashSet<ItemId> = chk
        .routed
        .iter()
        .filter(|(_, it)| members.contains(&it.net) && !it.flags.contains('F') && !it.flags.contains('H'))
        .filter(|(_, it)| match it.geom {
            RoutedGeom::Seg { layer, a, b } => !fixed.contains(&(it.net, layer, a, b)) && !fixed.contains(&(it.net, layer, b, a)),
            RoutedGeom::Via { p, .. } => !fixed.contains(&(it.net, LayerId::MAX, p, p)),
        })
        .map(|(id, _)| id)
        .collect();
    let (bands, rstat, kouts) = plan_reservations_with(chk, w, g, par, &pairs, &movable, short);
    let mut s = String::new();
    for b in &bands {
        if let Shape::Poly { pts, .. } = &b.s {
            let _ = write!(s, "BAND {} {} {} {}", b.net, b.layer, b.clr, pts.len());
            for p in pts {
                let _ = write!(s, " {} {}", p.x, p.y);
            }
            s.push('\n');
        }
    }
    for (n, d, a, p) in &rstat {
        let _ = writeln!(s, "RES {} {} need={:.0} area={:.0} placed={:.0}", n, chk.board.nets[*n as usize].name.replace(' ', "%20"), d, a, p);
    }
    let mut nx = 0usize;
    for (bi, b) in bands.iter().enumerate() {
        let mut xs: BTreeSet<NetId> = BTreeSet::new();
        for (id, it) in chk.routed.iter() {
            if it.net == b.net || !movable.contains(&id) {
                continue;
            }
            let hit = match it.geom {
                RoutedGeom::Seg { layer, a, b: bq } => layer == b.layer && !band_clear_in(std::slice::from_ref(b), layer, a, bq, it.r, it.net),
                RoutedGeom::Via { p, .. } => (b.layer as usize) < nl && it.layers() & layer_bit(b.layer) != 0 && !band_clear_in(std::slice::from_ref(b), b.layer, p, p, it.r, it.net),
            };
            if hit {
                xs.insert(it.net);
            }
        }
        for n in xs {
            let _ = writeln!(s, "XING {} {}", bi, n);
            nx += 1;
        }
    }
    for (bi, (b, k)) in bands.iter().zip(&kouts).enumerate() {
        if k.len() >= 3 {
            let _ = write!(s, "KOUT {} {} {}", bi, b.layer, k.len());
            for p in k {
                let _ = write!(s, " {} {}", p.x, p.y);
            }
            s.push('\n');
        }
    }
    (s, bands.len(), nx)
}

/// Diagnostic (PCBR_TUNE_ROOM=1; M6 job B): per member net under its target, the room beside its straight tracks
/// (the reservation sites, up to 2 mm each side, fixed copper and the board edge never movable) when
/// (0) only the members' untune shortcuts may move (the reservation rule), (1) the non-members' copper may move too,
/// (2) every other net's copper may move; with the owners of the routed copper inside the 2 mm sites.
fn room_owners(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, pairs: &HashSet<NetId>) -> String {
    let routes = w.to_routes("eval");
    let quants = build_quants(&mut chk.board, &routes, g, par);
    let members: HashSet<NetId> = g.member_nets().into_iter().collect();
    let movable: HashSet<ItemId> = w.cur.iter().filter(|c| c.alive && c.t.flags.contains('U') && members.contains(&c.t.net)).map(|c| c.id).collect();
    let mut need: Vec<(NetId, f64)> = quants
        .iter()
        .filter(|(n, _)| !pairs.contains(n))
        .map(|(n, qs)| (*n, qs.iter().map(|q| q.target - q.total).fold(0.0, f64::max)))
        .filter(|x| x.1 > 300_000.0)
        .collect();
    need.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(a.0.cmp(&b.0)));
    const HMAX: i64 = 2_000_000;
    const HQ: i64 = 50_000;
    let mut out = String::new();
    for (net, d) in need {
        let tr_all: Vec<usize> = w.tracks_of(net).into_iter().filter(|&t| w.cur[t].alive && w.cur[t].arc.is_none() && is_octilinear(w.cur[t].t.a, w.cur[t].t.b)).collect();
        let Some(&tw) = tr_all.iter().max_by(|&&x, &&y| dist(w.cur[x].t.a, w.cur[x].t.b).partial_cmp(&dist(w.cur[y].t.a, w.cur[y].t.b)).unwrap()) else {
            continue;
        };
        let wd = w.cur[tw].t.width;
        let cls = chk.board.nets[net as usize].cls;
        let clr = chk.board.track_rule(cls, w.cur[tw].t.layer, &Shape::Capsule { a: w.cur[tw].t.a, b: w.cur[tw].t.b, r: (wd + 1) / 2 }).map_or(wd, |r| r.clr);
        let np = g.netp.get(&net).cloned().unwrap_or_default();
        let s_m = if np.spacing > 0 { np.spacing.max(2 * wd) } else { (2 * clr).max(3 * wd) };
        let want = d * 1.3 * (2 * (wd + s_m)) as f64 / 2.0;
        let hmin = ((3 * wd).max(250_000) + HQ - 1) / HQ * HQ;
        let mut cap = [0.0f64; 3];
        let mut own: BTreeMap<(u8, NetId), usize> = BTreeMap::new();
        // owner hits on fixed copper (flag F or H: escapes, frozen members, human copper), per class
        let mut fixed_hits = [0usize; 3];
        for &t in &tr_all {
            let tr = w.cur[t].t.clone();
            if dist(tr.a, tr.b) < (6 * wd) as f64 {
                continue;
            }
            let Some((_, n)) = dir_of(tr.a, tr.b) else { continue };
            let span = n as f64 * if tr.a.x != tr.b.x && tr.a.y != tr.b.y { SQRT_2 } else { 1.0 };
            for side in [-1i32, 1] {
                // the routed copper in the site h tall, by class (0 member shortcut, 1 non-member, 2 other member
                // copper); None when fixed copper or the board edge is in it
                let probe = |chk: &mut Checker, w: &mut Work, h: i64| -> Option<Vec<(u8, NetId, bool)>> {
                    let (_, probes) = band_rect(&tr, side, h, 0, n)?;
                    let mut v = Vec::new();
                    for &(a, b, pw) in &probes {
                        let pid = w.synth_profile(chk, net, pw);
                        for c in chk.legal_segment(pid, tr.layer, a, b, net) {
                            match c {
                                Conflict::Rule(k) => {
                                    if matches!(k, RuleKind::OutsideBoard) {
                                        return None;
                                    }
                                }
                                Conflict::Static(..) => return None,
                                Conflict::Routed(id, _) => {
                                    let on = chk.routed.get(id).map_or(NetId::MAX, |it| it.net);
                                    let fx = chk.routed.get(id).is_some_and(|it| it.flags.contains('F') || it.flags.contains('H'));
                                    let k = if movable.contains(&id) { 0 } else if !members.contains(&on) { 1 } else { 2 };
                                    v.push((k, on, fx));
                                }
                            }
                        }
                    }
                    Some(v)
                };
                for m in 0..3u8 {
                    let ok = |chk: &mut Checker, w: &mut Work, h: i64| probe(chk, w, h).is_some_and(|v| v.iter().all(|x| x.0 <= m));
                    if !ok(chk, w, hmin) {
                        continue;
                    }
                    let h = if ok(chk, w, HMAX) {
                        HMAX
                    } else {
                        let (mut lo, mut hi) = (hmin / HQ, HMAX / HQ);
                        while hi - lo > 1 {
                            let mid = (lo + hi) / 2;
                            if ok(chk, w, mid * HQ) {
                                lo = mid;
                            } else {
                                hi = mid;
                            }
                        }
                        lo * HQ
                    };
                    cap[m as usize] += span * h as f64;
                }
                // owners: the largest site free of fixed copper
                let mut h = HMAX;
                while h >= hmin {
                    if let Some(v) = probe(chk, w, h) {
                        for x in v {
                            *own.entry((x.0, x.1)).or_insert(0) += 1;
                            if x.2 {
                                fixed_hits[x.0 as usize] += 1;
                            }
                        }
                        break;
                    }
                    h -= 4 * HQ;
                }
            }
        }
        let name = |n: NetId| if (n as usize) < chk.board.nets.len() { chk.board.nets[n as usize].name.replace(' ', "%20") } else { "?".into() };
        let list = |k: u8| -> String {
            let mut v: Vec<(NetId, usize)> = own.iter().filter(|((c, _), _)| *c == k).map(|((_, n), c)| (*n, *c)).collect();
            v.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
            v.iter().map(|(n, c)| format!("{}:{}", name(*n), c)).collect::<Vec<_>>().join(",")
        };
        let _ = writeln!(
            out,
            "ROOM {} {} need_mm={:.2} want_mm2={:.2} cap0_mm2={:.2} cap1_mm2={:.2} cap2_mm2={:.2} shortcuts=[{}] nonmembers=[{}] members=[{}] fixed_hits={}/{}/{}",
            net,
            name(net),
            d * 1e-6,
            want * 1e-12,
            cap[0] * 1e-12,
            cap[1] * 1e-12,
            cap[2] * 1e-12,
            list(0),
            list(1),
            list(2),
            fixed_hits[0],
            fixed_hits[1],
            fixed_hits[2]
        );
    }
    out
}

/// The room beside track `tr` on `side`, `h` tall, over base steps s0..s1 (a width away from the track's ends): the
/// rectangle from the track's edge to h beyond it, and the probes that test it with the checker (a body capsule and
/// thin capsules along its outer and end edges): (a, b, width).
fn band_rect(tr: &Track, side: i32, h: i64, s0: i64, s1: i64) -> Option<(Shape, Vec<(Pt, Pt, i64)>)> {
    let (db, n) = dir_of(tr.a, tr.b)?;
    let ul = if db % 2 == 1 { SQRT_2 } else { 1.0 };
    let perp = (db as i32 + 2 * side + 8) as usize % 8;
    let st = |x: f64| (x / ul).ceil() as i64;
    let e = st(tr.width as f64);
    let (s0, s1) = (s0.max(e), s1.min(n - e));
    let o0 = st((tr.width / 2 + 1) as f64);
    let o1 = ((tr.width / 2 + h) as f64 / ul).floor() as i64;
    if s1 - s0 < 2 || o1 - o0 < 2 {
        return None;
    }
    let c = |s: i64, o: i64| step(step(tr.a, db, s), perp, o);
    let mut pts = vec![c(s0, o0), c(s1, o0), c(s1, o1), c(s0, o1)];
    let area2: i128 = (0..4).map(|k| (pts[k].x as i128) * (pts[(k + 1) % 4].y as i128) - (pts[(k + 1) % 4].x as i128) * (pts[k].y as i128)).sum();
    if area2 < 0 {
        pts.reverse();
    }
    const EW: i64 = 20_000;
    let ei = st((EW / 2) as f64);
    let mut probes = vec![(c(s0 + ei, o1 - ei), c(s1 - ei, o1 - ei), EW), (c(s0 + ei, o0 + ei), c(s0 + ei, o1 - ei), EW), (c(s1 - ei, o0 + ei), c(s1 - ei, o1 - ei), EW)];
    let (ls, lo) = (s1 - s0, o1 - o0);
    if ls >= lo {
        let hs = lo / 2;
        if ls - 2 * hs >= 1 {
            probes.push((c(s0 + hs, o0 + hs), c(s1 - hs, o0 + hs), (lo as f64 * ul) as i64 / 50_000 * 50_000));
        }
    } else {
        let hs = ls / 2;
        if lo - 2 * hs >= 1 {
            probes.push((c(s0 + hs, o0 + hs), c(s0 + hs, o1 - hs), (ls as f64 * ul) as i64 / 50_000 * 50_000));
        }
    }
    probes.retain(|p| p.0 != p.1 && p.2 > 0);
    Some((Shape::Poly { pts, r: 0 }, probes))
}
// ------------------------------------------------------------------------------------------------ parameters

#[derive(Clone, Debug)]
pub struct Params {
    /// untune: minimum length a replacement must save
    pub min_save: i64,
    /// untune: minimum absolute turning of a replaced section (radians); one accordion bump turns 2 pi
    pub min_turn: f64,
    /// untune: anchor items (section ends) are straight items at least this long, arcs, or chain ends
    pub anchor_len: i64,
    /// untune: cap of exact tests per chain
    pub max_tests: usize,
    /// tune: amplitude cap when the class has no human patterns
    pub amp_default: i64,
    /// tune: margin kept inside a length window and above the skew floor
    pub win_margin: i64,
    /// tune: extra margin on fromTo rules (KiCad 9.0.8 does not measure fromTo paths the same way twice)
    pub fromto_margin: i64,
    /// tune: own-net gap of meander copper to the net's other copper
    pub own_gap_w: f64,
    /// tune, second pass: pitch 2 w, amplitude up to `amp_relaxed`, segments down to one bump long
    pub relaxed: bool,
    /// amplitude cap of the relaxed passes (2 mm; the third pass for nets under their hard minimum: 6 mm)
    pub amp_relaxed: i64,
    /// chamfers of w/2 on nets measured whole (KiCad sums their tracks; fromTo nets keep chamfers > w)
    pub fine_chamfer: bool,
    /// last pass for nets still under their hard minimum: any straight piece (stubs too, a chamfer from its ends),
    /// and the meander copper made here again (nested bumps fill the area a tall bump reached)
    pub deep: bool,
    /// A13 margin cap (nm): targets are L_min,hard + min(0.5 tol, cap) (ARCH A13, default 1 mm,
    /// PCBR_TUNE_A13_CAP_MM); None = plain A4 (PCBR_TUNE_A4=1: T - 0.5 tol, window floors + margin)
    pub skew_cap: Option<i64>,
    /// grow by detours (ARCH R6): a track is replaced by a path through a waypoint in the free space around it
    pub detour: bool,
    /// detour pass for the nets still under their hard minimum after the deep pass (PCBR_TUNE_DETOUR=0: off)
    pub detour_pass: bool,
}

impl Default for Params {
    fn default() -> Self {
        Params {
            min_save: 100_000,
            min_turn: 300f64.to_radians(),
            anchor_len: 200_000,
            max_tests: 4000,
            amp_default: 1_000_000,
            win_margin: 100_000,
            fromto_margin: 100_000,
            own_gap_w: 1.0,
            relaxed: false,
            amp_relaxed: 2_000_000,
            fine_chamfer: std::env::var("PCBR_TUNE_FINE").map_or(true, |v| v != "0"),
            deep: false,
            skew_cap: if std::env::var("PCBR_TUNE_A4").is_ok_and(|v| v == "1") {
                None
            } else {
                Some(std::env::var("PCBR_TUNE_A13_CAP_MM").ok().and_then(|v| v.parse::<f64>().ok()).map_or(1_000_000, |mm| (mm * 1e6) as i64))
            },
            detour: false,
            detour_pass: std::env::var("PCBR_TUNE_DETOUR").map_or(true, |v| v != "0"),
        }
    }
}

// ------------------------------------------------------------------------------------------------ untune

#[derive(Clone, Debug, Default)]
pub struct UntuneNet {
    pub net: NetId,
    pub sections: usize,
    pub removed: f64,
    pub tests: usize,
    pub skipped: String,
}

/// Octilinear 1- or 2-segment connections from p to q (2-segment: diagonal first, then straight first).
fn octi_paths(p: Pt, q: Pt) -> Vec<Vec<Pt>> {
    if p == q {
        return vec![];
    }
    if is_octilinear(p, q) {
        return vec![vec![p, q]];
    }
    let (dx, dy) = (q.x - p.x, q.y - p.y);
    let m = dx.abs().min(dy.abs());
    let (sx, sy) = (dx.signum(), dy.signum());
    let b1 = Pt::new(p.x + sx * m, p.y + sy * m);
    let b2 = Pt::new(q.x - sx * m, q.y - sy * m);
    vec![vec![p, b1, q], vec![p, b2, q]]
}

fn octi_len(p: Pt, q: Pt) -> f64 {
    let dx = (q.x - p.x).abs() as f64;
    let dy = (q.y - p.y).abs() as f64;
    dx.max(dy) + (SQRT_2 - 1.0) * dx.min(dy)
}

/// Convex hull (CCW) of points, Andrew's monotone chain.
fn hull(mut pts: Vec<Pt>) -> Vec<Pt> {
    pts.sort_unstable();
    pts.dedup();
    if pts.len() < 3 {
        return pts;
    }
    let cross = |o: Pt, a: Pt, b: Pt| -> i128 { (a.x - o.x) as i128 * (b.y - o.y) as i128 - (a.y - o.y) as i128 * (b.x - o.x) as i128 };
    let mut lo: Vec<Pt> = Vec::new();
    for &p in &pts {
        while lo.len() >= 2 && cross(lo[lo.len() - 2], lo[lo.len() - 1], p) <= 0 {
            lo.pop();
        }
        lo.push(p);
    }
    let mut hi: Vec<Pt> = Vec::new();
    for &p in pts.iter().rev() {
        while hi.len() >= 2 && cross(hi[hi.len() - 2], hi[hi.len() - 1], p) <= 0 {
            hi.pop();
        }
        hi.push(p);
    }
    lo.pop();
    hi.pop();
    lo.extend(hi);
    lo
}

/// Point within `tol` of the convex polygon (CCW).
fn in_hull(h: &[Pt], p: Pt, tol: f64) -> bool {
    if h.len() < 3 {
        return h.iter().any(|&q| dist(p, q) <= tol) || (h.len() == 2 && seg_point_dist(h[0], h[1], p) <= tol);
    }
    let mut inside = true;
    for i in 0..h.len() {
        let a = h[i];
        let b = h[(i + 1) % h.len()];
        let cr = (b.x - a.x) as f64 * (p.y - a.y) as f64 - (b.y - a.y) as f64 * (p.x - a.x) as f64;
        if cr < 0.0 {
            inside = false;
            break;
        }
    }
    if inside {
        return true;
    }
    (0..h.len()).any(|i| seg_point_dist(h[i], h[(i + 1) % h.len()], p) <= tol)
}

fn seg_point_dist(a: Pt, b: Pt, p: Pt) -> f64 {
    let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
    let l2 = dx * dx + dy * dy;
    if l2 <= 0.0 {
        return dist(a, p);
    }
    let t = (((p.x - a.x) as f64 * dx + (p.y - a.y) as f64 * dy) / l2).clamp(0.0, 1.0);
    let (x, y) = (a.x as f64 + t * dx, a.y as f64 + t * dy);
    ((p.x as f64 - x).powi(2) + (p.y as f64 - y).powi(2)).sqrt()
}

/// Replaces the meanders of `net`: one pass over its chains on every layer. Returns the stats.
fn untune_net(chk: &mut Checker, w: &mut Work, net: NetId, par: &Params) -> UntuneNet {
    let mut st = UntuneNet { net, ..Default::default() };
    let nl = chk.board.layers.len() as LayerId;
    for _pass in 0..3 {
        let mut changed = false;
        for layer in 0..nl {
            let chs = chains(&chk.board, w, net, layer);
            for ch in chs {
                let (n, s) = untune_chain(chk, w, net, &ch, par);
                st.sections += n;
                st.removed += s;
                changed |= n > 0;
            }
        }
        if !changed {
            break;
        }
    }
    st
}

/// Can items i..j of chain `ch` be replaced by the shortest octilinear path between their end points (a straight
/// any-angle segment when `any_angle` and the octilinear path would need a piece shorter than 2 w)? The path must stay
/// in the section's convex hull (`hull_check`), be legal, make no new same-net contact, and removing the section must
/// not cut same-net copper that touches it elsewhere. Returns (path, width).
fn try_section(chk: &mut Checker, w: &mut Work, net: NetId, ch: &Chain, i: usize, j: usize, own: &[(Shape, usize)], hull_check: bool, any_angle: bool) -> Option<(Vec<Pt>, i64)> {
    let sec: Vec<&Item> = ch.items[i..j].iter().collect();
    let width = sec.iter().max_by(|a, b| a.len.partial_cmp(&b.len).unwrap()).unwrap().width;
    let sec_tracks: HashSet<usize> = sec.iter().flat_map(|it| it.tracks.iter().copied()).collect();
    let (pre, post) = chain_nbrs(ch, i, j, width);
    let mut skip = sec_tracks.clone();
    skip.extend(pre.iter().copied());
    skip.extend(post.iter().copied());
    let ends = [ch.pts[i], ch.pts[j]];
    let sec_ok = sec.iter().all(|it| {
        it.tracks.iter().all(|&t| {
            let tt = &w.cur[t].t;
            own_clear(own, &Shape::Capsule { a: tt.a, b: tt.b, r: (tt.width + 1) / 2 }, 0, &skip, &ends, width)
        })
    });
    if !sec_ok {
        if debug_on() {
            eprintln!("DEBUG net {} L{} section {}..{} touches own copper elsewhere; ends {:?}", net, ch.layer, i, j, ends);
            for it in &sec {
                for &t in &it.tracks {
                    let tt = &w.cur[t].t;
                    let s = Shape::Capsule { a: tt.a, b: tt.b, r: (tt.width + 1) / 2 };
                    for (o, tag) in own {
                        if (*tag < usize::MAX - 1 && skip.contains(tag)) || shape_ge(&s, o, 0) {
                            continue;
                        }
                        if ends.iter().any(|&p| !shape_ge(&Shape::Circle { c: p, r: width }, o, 1)) {
                            continue;
                        }
                        let what = if *tag == usize::MAX { "via".to_string() } else if *tag == usize::MAX - 1 { "pad".to_string() } else { format!("track {:?}-{:?}", w.cur[*tag].t.a, w.cur[*tag].t.b) };
                        eprintln!("   track {} {:?}-{:?} hits {} bbox {:?}", t, tt.a, tt.b, what, o.bbox());
                    }
                }
            }
        }
        return None;
    }
    let hl = if hull_check {
        let mut hp: Vec<Pt> = Vec::new();
        for it in &sec {
            for &t in &it.tracks {
                hp.push(w.cur[t].t.a);
                hp.push(w.cur[t].t.b);
            }
        }
        hull(hp)
    } else {
        Vec::new()
    };
    let pid = w.synth_profile(chk, net, width);
    let mut paths = octi_paths(ch.pts[i], ch.pts[j]);
    if any_angle && paths.len() == 2 {
        let short = paths.iter().all(|p| (0..p.len() - 1).any(|k| dist(p[k], p[k + 1]) < 2.0 * width as f64));
        if short {
            paths = vec![vec![ch.pts[i], ch.pts[j]]];
        }
    }
    let in_h = |p: &[Pt]| !hull_check || p.len() != 3 || in_hull(&hl, p[1], width as f64 / 2.0 + 1.0);
    let sk = (&sec_tracks, &pre[..], &post[..]);
    for path in &paths {
        if in_h(path) && path_fits(chk, net, ch, i, j, own, pid, width, path, sk) {
            return Some((path.clone(), width));
        }
    }
    None
}

/// Chain neighbours of items i..j: the adjacent item on each side, plus further items while the run is shorter than
/// 2 w (a short corner piece at the section's end lets the section's copper overlap the item after it).
fn chain_nbrs(ch: &Chain, i: usize, j: usize, width: i64) -> (Vec<usize>, Vec<usize>) {
    let m = ch.items.len();
    let mut pre: Vec<usize> = Vec::new();
    let mut run = 0.0;
    let mut v = i;
    while v > 0 && (v == i || run < 2.0 * width as f64) {
        v -= 1;
        pre.extend(ch.items[v].tracks.iter().copied());
        run += ch.items[v].len;
    }
    let mut post: Vec<usize> = Vec::new();
    run = 0.0;
    let mut v = j;
    while v < m && (v == j || run < 2.0 * width as f64) {
        post.extend(ch.items[v].tracks.iter().copied());
        run += ch.items[v].len;
        v += 1;
    }
    (pre, post)
}

fn plen(p: &[Pt]) -> f64 {
    p.windows(2).map(|v| dist(v[0], v[1])).sum()
}

/// Is `path` a legal replacement of items i..j of `ch`: no hairpin against the items that stay, every segment legal
/// (bands included), no new contact with the net's own copper (the neighbour items may touch only the path segment
/// they join)? `sk`: the section's tracks and the chain neighbours before and after it.
#[allow(clippy::too_many_arguments)]
fn path_fits(chk: &Checker, net: NetId, ch: &Chain, i: usize, j: usize, own: &[(Shape, usize)], pid: u32, width: i64, path: &[Pt], sk: (&HashSet<usize>, &[usize], &[usize])) -> bool {
    let m = ch.items.len();
    let d_first = ang(path[0], path[1]);
    let d_last = ang(path[path.len() - 2], path[path.len() - 1]);
    if (i > 0 && norm_pi(d_first - ch.items[i - 1].d1).abs() > 0.75 * PI + 1e-9) || (j < m && norm_pi(ch.items[j].d0 - d_last).abs() > 0.75 * PI + 1e-9) {
        if debug_on() {
            eprintln!("DEBUG net {} L{} section {}..{} path {:?} hairpin", net, ch.layer, i, j, path);
        }
        return false;
    }
    for k in 0..path.len() - 1 {
        let (a, b) = (path[k], path[k + 1]);
        let legal = if is_octilinear(a, b) {
            seg_ok(chk, pid, ch.layer, a, b, net)
        } else {
            a != b
                && band_ok(chk, pid, ch.layer, a, b, net)
                && chk.legal_segment(pid, ch.layer, a, b, net).iter().all(|c| matches!(c, Conflict::Rule(RuleKind::Width) | Conflict::Rule(RuleKind::LayerRole) | Conflict::Rule(RuleKind::NotOctilinear)))
        };
        if !legal {
            if debug_on() {
                eprintln!("DEBUG net {} L{} seg ({},{})-({},{}) w {} conflicts {:?}", net, ch.layer, a.x, a.y, b.x, b.y, width, chk.legal_segment(pid, ch.layer, a, b, net));
            }
            return false;
        }
        let mut skip = sk.0.clone();
        if k == 0 {
            skip.extend(sk.1.iter().copied());
        }
        if k == path.len() - 2 {
            skip.extend(sk.2.iter().copied());
        }
        let allow: Vec<Pt> = if k == 0 && k == path.len() - 2 { vec![a, b] } else if k == 0 { vec![a] } else if k == path.len() - 2 { vec![b] } else { vec![] };
        let cap = Shape::Capsule { a, b, r: (width + 1) / 2 };
        if !own_clear(own, &cap, 1000, &skip, &allow, width / 2) {
            if debug_on() {
                eprintln!("DEBUG net {} L{} seg ({},{})-({},{}) w {} own-net contact", net, ch.layer, a.x, a.y, b.x, b.y, width);
            }
            return false;
        }
    }
    true
}

/// Shortest legal octilinear path a → b on `layer` that keeps out of the other nets' reservations: A* on a lattice of
/// pitch `pitch` anchored at a, inside `win`, the goal reached by a one- or two-segment link, then pulled tight.
/// None when no path is shorter than `max_len` or `max_exp` nodes are expanded first.
#[allow(clippy::too_many_arguments)]
fn route_around(chk: &Checker, pid: u32, layer: LayerId, net: NetId, a: Pt, b: Pt, win: BBox, pitch: i64, max_len: f64, max_exp: usize) -> Option<Vec<Pt>> {
    const D8: [(i32, i32); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];
    let pos = |k: (i32, i32)| Pt::new(a.x + k.0 as i64 * pitch, a.y + k.1 as i64 * pitch);
    let reach = 2 * pitch + pitch / 2;
    let link_ok = |c: &Vec<Pt>| c.windows(2).all(|s| seg_ok(chk, pid, layer, s[0], s[1], net));
    // per node: (g, parent, closed)
    let mut best: HashMap<(i32, i32), (f64, (i32, i32), bool)> = HashMap::new();
    let mut heap = std::collections::BinaryHeap::new();
    best.insert((0, 0), (0.0, (0, 0), false));
    heap.push((std::cmp::Reverse(octi_len(a, b) as i64), (0i32, 0i32)));
    let mut exp = 0usize;
    while let Some((_, k)) = heap.pop() {
        let (g, _, closed) = best[&k];
        if closed {
            continue;
        }
        best.get_mut(&k).unwrap().2 = true;
        exp += 1;
        if exp > max_exp {
            return None;
        }
        let p = pos(k);
        if (b.x - p.x).abs() <= reach && (b.y - p.y).abs() <= reach {
            let tail = if p == b { Some(vec![p]) } else { octi_paths(p, b).into_iter().find(link_ok) };
            if let Some(tail) = tail.filter(|t| g + plen(t) < max_len) {
                let mut rev = Vec::new();
                let mut c = k;
                loop {
                    rev.push(pos(c));
                    let par = best[&c].1;
                    if par == c {
                        break;
                    }
                    c = par;
                }
                rev.reverse();
                rev.extend_from_slice(&tail[1..]);
                let pts = simplify(rev);
                // pulled tight: from each point, the farthest later point a legal link reaches (no turn over 90°)
                let mut out = vec![pts[0]];
                let mut s = 0;
                while s + 1 < pts.len() {
                    let mut next = (s + 1, vec![pts[s + 1]]);
                    for e in (s + 2..pts.len()).rev() {
                        let back = if out.len() >= 2 { Some(out[out.len() - 2]) } else { None };
                        let fits = |c: &Vec<Pt>| {
                            let mut v: Vec<Pt> = back.into_iter().collect();
                            v.extend_from_slice(c);
                            v.windows(3).all(|q| (q[1].x - q[0].x) as i128 * (q[2].x - q[1].x) as i128 + (q[1].y - q[0].y) as i128 * (q[2].y - q[1].y) as i128 >= 0) && link_ok(c)
                        };
                        if let Some(c) = octi_paths(pts[s], pts[e]).into_iter().find(fits) {
                            next = (e, c[1..].to_vec());
                            break;
                        }
                    }
                    out.extend(next.1);
                    s = next.0;
                }
                let out = simplify(out);
                // no turn over 90° left from the lattice
                let acute = out.windows(3).any(|q| ((q[1].x - q[0].x) as i128 * (q[2].x - q[1].x) as i128 + (q[1].y - q[0].y) as i128 * (q[2].y - q[1].y) as i128) < 0);
                return if acute { None } else { Some(out) };
            }
        }
        for (dx, dy) in D8 {
            let nk = (k.0 + dx, k.1 + dy);
            let np = pos(nk);
            if np.x < win.x0 || np.x > win.x1 || np.y < win.y0 || np.y > win.y1 {
                continue;
            }
            let ng = g + dist(p, np);
            if ng + octi_len(np, b) >= max_len || best.get(&nk).is_some_and(|e| e.2 || e.0 <= ng + 1e-6) {
                continue;
            }
            if !seg_ok(chk, pid, layer, p, np, net) {
                continue;
            }
            best.insert(nk, (ng, k, false));
            heap.push((std::cmp::Reverse((ng + octi_len(np, b)) as i64), nk));
        }
    }
    if debug_on() {
        let near = best.keys().filter(|k| (pos(**k).x - b.x).abs() <= reach && (pos(**k).y - b.y).abs() <= reach).count();
        eprintln!("DEBUG route_around net {} L{} {:?}->{:?} pitch {} max_len {:.0}: exhausted after {} nodes ({} near the goal)", net, layer, a, b, pitch, max_len, exp, near);
    }
    None
}

/// Replaces items i..j of `ch` by `path`; returns the length removed.
fn apply_section(chk: &mut Checker, w: &mut Work, net: NetId, ch: &Chain, i: usize, j: usize, path: &[Pt], width: i64) -> f64 {
    let before: f64 = ch.items[i..j].iter().map(|it| it.len).sum();
    for it in &ch.items[i..j] {
        for &t in &it.tracks {
            w.remove_track(chk, t);
        }
    }
    let mut after = 0.0;
    let mut added = Vec::new();
    for k in 0..path.len() - 1 {
        added.push(w.add_track(chk, net, ch.layer, width, path[k], path[k + 1], "U"));
        after += dist(path[k], path[k + 1]);
    }
    if let Some(log) = w.seclog.as_mut() {
        let removed: Vec<usize> = ch.items[i..j].iter().flat_map(|it| it.tracks.iter().copied()).collect();
        log.push((net, removed, added, before - after));
    }
    before - after
}

/// One member item of a KiCad tuning pattern: (net, layer, start, end, Some(mid) for arcs).
pub type PatMember = (NetId, LayerId, Pt, Pt, Option<Pt>);

/// The human's KiCad tuning-pattern objects (`py\tune_prep.py` patterns.txt): per pattern its member tracks.
#[derive(Clone, Debug, Default)]
pub struct Patterns {
    /// (mode, main net or -1, members)
    pub pats: Vec<(String, i64, Vec<PatMember>)>,
}

impl Patterns {
    pub fn read(path: &str) -> Result<Patterns, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
        let mut p = Patterns::default();
        for raw in text.lines() {
            let t: Vec<&str> = raw.split_ascii_whitespace().collect();
            let int = |i: usize| -> i64 { t.get(i).and_then(|s| s.parse().ok()).unwrap_or(-1) };
            match t.first().copied() {
                Some("PAT") => p.pats.push((t.get(2).unwrap_or(&"-").to_string(), int(5), Vec::new())),
                Some("PSEG") => {
                    if let Some(x) = p.pats.last_mut() {
                        if int(2) >= 0 && int(3) >= 0 {
                            x.2.push((int(2) as NetId, int(3) as LayerId, Pt::new(int(4), int(5)), Pt::new(int(6), int(7)), None));
                        }
                    }
                }
                Some("PARC") => {
                    if let Some(x) = p.pats.last_mut() {
                        if int(2) >= 0 && int(3) >= 0 {
                            x.2.push((int(2) as NetId, int(3) as LayerId, Pt::new(int(4), int(5)), Pt::new(int(8), int(9)), Some(Pt::new(int(6), int(7)))));
                        }
                    }
                }
                _ => {}
            }
        }
        Ok(p)
    }
}

/// Adds a later pass's result to a net's untune stats; the skip notes of the later pass replace the earlier ones
/// (except missing members, which a later pass sees as missing once replaced).
fn merge_untune(s: &mut UntuneNet, s2: UntuneNet) {
    s.sections += s2.sections;
    s.removed += s2.removed;
    s.tests += s2.tests;
    let keep = s.skipped.split(',').filter(|e| e.contains("miss")).map(|e| e.to_string());
    let new = s2.skipped.split(',').filter(|e| !e.is_empty() && !e.contains("miss")).map(|e| e.to_string());
    s.skipped = keep.chain(new).filter(|e| !e.is_empty()).map(|e| format!("{},", e)).collect();
}

fn debug_on() -> bool {
    static D: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *D.get_or_init(|| std::env::var_os("PCBR_TUNE_DEBUG").is_some())
}

fn near(p: Pt, q: Pt) -> bool {
    (p.x - q.x).abs() <= 5 && (p.y - q.y).abs() <= 5
}

/// The live tracks of `net` that are members of one pattern (whole arc groups), their layers, and the number of
/// members not found.
fn match_members(w: &Work, net: NetId, mem: &[PatMember]) -> (HashSet<usize>, Vec<LayerId>, usize) {
    let mut members: HashSet<usize> = HashSet::new();
    let mut layers: Vec<LayerId> = Vec::new();
    let mut missing = 0;
    let own = w.tracks_of(net);
    for &(_n, layer, a, b, mid) in mem.iter().filter(|m| m.0 == net) {
        let found = own.iter().copied().find(|&i| {
            let c = &w.cur[i];
            if c.t.layer != layer {
                return false;
            }
            match mid {
                None => c.arc.is_none() && ((near(c.t.a, a) && near(c.t.b, b)) || (near(c.t.a, b) && near(c.t.b, a))),
                Some(_) => c.arc.is_some_and(|ai| {
                    let g = &w.arcs[ai];
                    let f = &w.cur[g.tracks[0]].t;
                    let l = &w.cur[*g.tracks.last().unwrap()].t;
                    (near(f.a, a) && near(l.b, b)) || (near(f.a, b) && near(l.b, a))
                }),
            }
        });
        match found {
            Some(i) => {
                match w.cur[i].arc {
                    Some(ai) => members.extend(w.arcs[ai].tracks.iter().copied()),
                    None => {
                        members.insert(i);
                    }
                }
                if !layers.contains(&layer) {
                    layers.push(layer);
                }
            }
            None => missing += 1,
        }
    }
    (members, layers, missing)
}

/// Legality of an added track as the checker sees it now (octilinear rules waived for any-angle bases).
fn track_legal(chk: &mut Checker, w: &mut Work, i: usize) -> bool {
    let t = w.cur[i].t.clone();
    let pid = w.synth_profile(chk, t.net, t.width);
    chk.legal_segment(pid, t.layer, t.a, t.b, t.net)
        .iter()
        .all(|c| matches!(c, Conflict::Rule(RuleKind::Width) | Conflict::Rule(RuleKind::LayerRole) | Conflict::Rule(RuleKind::NotOctilinear)))
}

/// Pattern untune of interleaved meanders (a base line blocked by a neighbour's meander that is itself blocked):
/// all remaining member copper is lifted out of the checker, every blocked net is untuned against the bases placed
/// so far, the copper left is put back, and any replacement whose base now conflicts is rolled back (repeated until
/// no conflict is left). Updates `stats`.
fn untune_patterns_joint(chk: &mut Checker, w: &mut Work, pats: &Patterns, stats: &mut [UntuneNet]) {
    let blocked: Vec<usize> = (0..stats.len()).filter(|&k| stats[k].skipped.contains("illegal")).collect();
    if blocked.is_empty() {
        return;
    }
    let mut lifted: Vec<usize> = Vec::new();
    for (_mode, _main, mem) in &pats.pats {
        let nets: HashSet<NetId> = mem.iter().map(|m| m.0).collect();
        for net in nets {
            let (ms, _, _) = match_members(w, net, mem);
            for t in ms {
                if w.cur[t].alive && !w.cur[t].lifted {
                    w.lift(chk, t);
                    lifted.push(t);
                }
            }
        }
    }
    w.seclog = Some(Vec::new());
    let mut new_sk: HashMap<usize, String> = HashMap::new();
    for &k in &blocked {
        let s2 = untune_net_patterns(chk, w, stats[k].net, pats, None);
        stats[k].tests += s2.tests;
        new_sk.insert(k, s2.skipped);
    }
    let log = w.seclog.take().unwrap_or_default();
    for &t in &lifted {
        w.unlift(chk, t);
    }
    let mut rolled = vec![false; log.len()];
    loop {
        let mut bad = None;
        'outer: for (e, (_net, _rem, added, _s)) in log.iter().enumerate() {
            if rolled[e] {
                continue;
            }
            for &t in added {
                if !track_legal(chk, w, t) {
                    bad = Some(e);
                    break 'outer;
                }
            }
        }
        let Some(e) = bad else { break };
        rolled[e] = true;
        for &t in &log[e].2 {
            w.remove_track(chk, t);
        }
        for &t in &log[e].1 {
            w.revive(chk, t);
        }
    }
    for &k in &blocked {
        let net = stats[k].net;
        let mut nsec = 0;
        let mut rem = 0.0;
        let mut nroll = 0;
        for (e, (n, _r, _a, s)) in log.iter().enumerate() {
            if *n != net {
                continue;
            }
            if rolled[e] {
                nroll += 1;
            } else {
                nsec += 1;
                rem += s;
            }
        }
        let st = &mut stats[k];
        st.sections += nsec;
        st.removed += rem;
        let keep: Vec<String> = st.skipped.split(',').filter(|e| e.contains("miss")).map(|e| e.to_string()).collect();
        let mut sk: Vec<String> = keep;
        sk.extend(new_sk[&k].split(',').filter(|e| !e.is_empty() && !e.contains("miss")).map(|e| e.to_string()));
        if nroll > 0 {
            sk.push(format!("joint_rolled_back{}", nroll));
        }
        st.skipped = sk.into_iter().filter(|e| !e.is_empty()).map(|e| format!("{},", e)).collect();
    }
}

/// Pattern-mode untune of `net`: on every chain that holds member items of a pattern, the section from the first to
/// the last member item is replaced by the straight base between its end points (the human's segment before tuning).
fn untune_net_patterns(chk: &mut Checker, w: &mut Work, net: NetId, pats: &Patterns, geo: Option<&Params>) -> UntuneNet {
    let mut st = UntuneNet { net, ..Default::default() };
    for (pi, (_mode, _main, mem)) in pats.pats.iter().enumerate() {
        if !mem.iter().any(|m| m.0 == net) {
            continue;
        }
        let (members, layers, missing) = match_members(w, net, mem);
        if missing > 0 {
            st.skipped.push_str(&format!("p{}:miss{},", pi, missing));
        }
        if members.is_empty() {
            continue;
        }
        for layer in layers {
            // one chain at a time; chains are rebuilt after every replacement (track ids change)
            let mut done: HashSet<usize> = HashSet::new();
            loop {
                let chs = chains(&chk.board, w, net, layer);
                let is_mem = |it: &Item, done: &HashSet<usize>| it.tracks.iter().all(|t| members.contains(t) && !done.contains(t));
                let Some(ch) = chs.into_iter().find(|c| c.items.iter().any(|it| is_mem(it, &done))) else {
                    break;
                };
                // the first contiguous run of member items (runs split by non-member copper are replaced one by one,
                // so no copper outside the pattern is removed)
                let inm: Vec<bool> = ch.items.iter().map(|it| is_mem(it, &done)).collect();
                let i = inm.iter().position(|&x| x).unwrap();
                let j = i + inm[i..].iter().position(|&x| !x).unwrap_or(inm.len() - i);
                for it in &ch.items[i..j] {
                    done.extend(it.tracks.iter().copied());
                }
                let save = ch.items[i..j].iter().map(|it| it.len).sum::<f64>() - dist(ch.pts[i], ch.pts[j]);
                if save < 1000.0 {
                    continue;
                }
                let own = own_shapes(&chk.board, w, net, layer);
                st.tests += 1;
                match try_section(chk, w, net, &ch, i, j, &own, false, true) {
                    Some((path, width)) => {
                        st.removed += apply_section(chk, w, net, &ch, i, j, &path, width);
                        st.sections += 1;
                    }
                    None => match geo {
                        // the straight base is blocked (the pattern follows a bent base, or copper sits on the base):
                        // the geometric untune inside the member run keeps the corners
                        Some(par) => {
                            let (n, s) = untune_chain_range(chk, w, net, &ch, par, i, j);
                            st.sections += n;
                            st.removed += s;
                            st.skipped.push_str(&format!("p{}:geo{:.2}of{:.2},", pi, s / 1e6, save / 1e6));
                        }
                        None => st.skipped.push_str(&format!("p{}:illegal{:.2},", pi, save / 1e6)),
                    },
                }
            }
        }
    }
    st
}

fn untune_chain(chk: &mut Checker, w: &mut Work, net: NetId, ch: &Chain, par: &Params) -> (usize, f64) {
    untune_chain_range(chk, w, net, ch, par, 0, ch.items.len())
}

/// Geometric untune of chain items lo..hi only (sections with end points in lo..=hi).
fn untune_chain_range(chk: &mut Checker, w: &mut Work, net: NetId, ch: &Chain, par: &Params, lo: usize, hi: usize) -> (usize, f64) {
    let m = ch.items.len();
    if m < 2 || hi < lo + 2 {
        return (0, 0.0);
    }
    // prefix length and absolute turning (items' own sweep + vertex turns)
    let mut lc = vec![0.0; m + 1];
    let mut cabs = vec![0.0; m + 1];
    let mut vturn = vec![0.0; m + 1];
    for v in 1..m {
        vturn[v] = norm_pi(ch.items[v].d0 - ch.items[v - 1].d1);
    }
    for v in 1..=m {
        lc[v] = lc[v - 1] + ch.items[v - 1].len;
        cabs[v] = cabs[v - 1] + ch.items[v - 1].sweep.abs() + if v >= 2 { vturn[v - 1].abs() } else { 0.0 };
    }
    let anchor: Vec<bool> = (0..=m)
        .map(|v| {
            v == lo || v == hi || v == 0 || v == m || {
                let long = |it: &Item| it.is_arc || it.len >= par.anchor_len as f64;
                long(&ch.items[v - 1]) || long(&ch.items[v])
            }
        })
        .collect();
    let av: Vec<usize> = (lo..=hi).filter(|&v| anchor[v]).collect();
    let mut cand: Vec<(f64, usize, usize)> = Vec::new();
    for (ai, &i) in av.iter().enumerate() {
        for &j in &av[ai + 1..] {
            let turn = cabs[j] - cabs[i] - if i >= 1 { vturn[i].abs() } else { 0.0 };
            if turn < par.min_turn {
                continue;
            }
            let save = lc[j] - lc[i] - octi_len(ch.pts[i], ch.pts[j]);
            if save < par.min_save as f64 {
                continue;
            }
            cand.push((save, i, j));
        }
    }
    if cand.is_empty() {
        return (0, 0.0);
    }
    cand.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap().then(a.1.cmp(&b.1)));
    let own = own_shapes(&chk.board, w, net, ch.layer);
    let mut taken: Vec<(usize, usize)> = Vec::new();
    let mut tests = 0usize;
    let mut accepted: Vec<(usize, usize, Vec<Pt>, i64)> = Vec::new();
    for &(_save, i, j) in &cand {
        if taken.iter().any(|&(a, b)| i < b && a < j) {
            continue;
        }
        if tests >= par.max_tests {
            break;
        }
        tests += 1;
        if let Some((path, width)) = try_section(chk, w, net, ch, i, j, &own, true, false) {
            taken.push((i, j));
            accepted.push((i, j, path, width));
        }
    }
    let mut removed = 0.0;
    let n = accepted.len();
    for (i, j, path, width) in accepted {
        removed += apply_section(chk, w, net, ch, i, j, &path, width);
    }
    let _ = &lc;
    (n, removed)
}

// ------------------------------------------------------------------------------------------------ attribution

/// Tracks of `net` on the KiCad from-to path between pads matching `ft` (collision graph: tracks, arcs, vias and pads
/// connect when their shapes overlap on a common layer, KiCad `CN_VISITOR`). None when no path is found.
fn fromto_tracks(b: &Board, w: &Work, net: NetId, ft: &(String, String)) -> Option<HashSet<usize>> {
    #[derive(Clone)]
    enum N {
        T(Vec<usize>),
        V(usize),
        P(usize),
    }
    let mut nodes: Vec<N> = Vec::new();
    let mut seen_arc = HashSet::new();
    for i in w.tracks_of(net) {
        if let Some(ai) = w.cur[i].arc {
            if w.arcs[ai].tracks.iter().all(|&t| w.cur[t].alive) {
                if seen_arc.insert(ai) {
                    nodes.push(N::T(w.arcs[ai].tracks.clone()));
                }
                continue;
            }
        }
        nodes.push(N::T(vec![i]));
    }
    for (vi, v) in w.vias.iter().enumerate() {
        if v.net == net {
            nodes.push(N::V(vi));
        }
    }
    for &pid in b.net_pads.get(net as usize)? {
        nodes.push(N::P(pid as usize));
    }
    let shapes: Vec<Vec<(LayerId, Shape)>> = nodes
        .iter()
        .map(|n| match n {
            N::T(ts) => ts.iter().map(|&t| {
                let tt = &w.cur[t].t;
                (tt.layer, Shape::Capsule { a: tt.a, b: tt.b, r: tt.width / 2 })
            }).collect(),
            N::V(vi) => {
                let v = &w.vias[*vi];
                let s = &b.spans[v.span as usize];
                let fl = w.vflash.iter().find(|x| x.0 == *vi).map(|x| x.1);
                (s.top..=s.bot)
                    .map(|l| {
                        // conditionally flashed layers connect by the hole only (length.rs cn_via_radius)
                        let r = match fl {
                            Some(m) if !(m & layer_bit(s.top) != 0 && m & layer_bit(s.bot) != 0 && (l == s.top || l == s.bot)) => v.drill / 2,
                            _ => v.dia / 2,
                        };
                        (l, Shape::Circle { c: v.p, r })
                    })
                    .collect()
            }
            N::P(pid) => {
                let mut v = Vec::new();
                for &sid in &b.pads[*pid].cu {
                    let s = &b.statics[sid as usize];
                    for l in 0..b.layers.len() as LayerId {
                        if s.layers & layer_bit(l) != 0 {
                            v.push((l, s.shape.clone()));
                        }
                    }
                }
                v
            }
        })
        .collect();
    let bbs: Vec<BBox> = shapes.iter().map(|v| v.iter().fold(BBox::EMPTY, |bb, (_, s)| bb.union(&s.bbox()))).collect();
    let n = nodes.len();
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by_key(|&i| bbs[i].x0);
    let mut adj = vec![Vec::new(); n];
    for (oi, &i) in order.iter().enumerate() {
        for &j in &order[oi + 1..] {
            if bbs[j].x0 > bbs[i].x1 {
                break;
            }
            if !bbs[i].overlaps(&bbs[j]) {
                continue;
            }
            let hit = shapes[i].iter().any(|(la, sa)| shapes[j].iter().any(|(lb, sb)| la == lb && !shape_ge(sa, sb, 0)));
            if hit {
                adj[i].push(j);
                adj[j].push(i);
            }
        }
    }
    for a in adj.iter_mut() {
        a.sort_unstable();
    }
    let pad_name = |pid: usize| {
        let p = &b.pads[pid];
        let r = &b.fps[p.fp as usize].reference;
        [format!("{}-{}", r, p.num), r.clone()]
    };
    let mut on: HashSet<usize> = HashSet::new();
    let mut found = false;
    for f in 0..n {
        let N::P(pf) = nodes[f] else { continue };
        if !pad_name(pf).iter().any(|s| length::wild_match(&ft.0, s)) {
            continue;
        }
        // BFS from the from-pad; the to-pad = a connected pad matching `to`
        let mut par = vec![usize::MAX; n];
        par[f] = f;
        let mut q = std::collections::VecDeque::from([f]);
        let mut to: Vec<usize> = Vec::new();
        while let Some(x) = q.pop_front() {
            if x != f {
                if let N::P(pt) = nodes[x] {
                    if pad_name(pt).iter().any(|s| length::wild_match(&ft.1, s)) {
                        to.push(x);
                    }
                }
            }
            for &y in &adj[x] {
                if par[y] == usize::MAX {
                    par[y] = x;
                    q.push_back(y);
                }
            }
        }
        if to.len() != 1 {
            continue;
        }
        found = true;
        let mut x = to[0];
        while x != f {
            if let N::T(ts) = &nodes[x] {
                on.extend(ts.iter().copied());
            }
            x = par[x];
        }
    }
    if found {
        Some(on)
    } else {
        None
    }
}

// ------------------------------------------------------------------------------------------------ meanders

/// One accordion period on a base segment, in lattice steps (FORMAT.md DIRS order: 0 = +x, 1 = (+1,+1), ...).
#[derive(Clone, Copy, Debug)]
struct BumpGeo {
    /// base direction index and side (+1: normal = dir + 2, -1: dir - 2)
    db: usize,
    side: i32,
    /// chamfer, leg and top steps (trapezoid); tri = triangular bump of k steps per flank (m, a unused)
    k: i64,
    m: i64,
    a: i64,
    tri: bool,
}

const DIRS: [(i64, i64); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];

fn dir_of(a: Pt, b: Pt) -> Option<(usize, i64)> {
    let (dx, dy) = (b.x - a.x, b.y - a.y);
    if !is_octilinear(a, b) {
        return None;
    }
    let n = dx.abs().max(dy.abs());
    let (sx, sy) = (dx.signum(), dy.signum());
    DIRS.iter().position(|&d| d == (sx, sy)).map(|i| (i, n))
}

#[inline]
fn step(p: Pt, d: usize, n: i64) -> Pt {
    let (dx, dy) = DIRS[d % 8];
    Pt::new(p.x + dx * n, p.y + dy * n)
}

impl BumpGeo {
    fn diag(&self) -> bool {
        self.db % 2 == 1
    }
    /// Base steps the bump spans.
    fn footprint(&self) -> i64 {
        if self.tri {
            if self.diag() {
                self.k
            } else {
                2 * self.k
            }
        } else if self.diag() {
            2 * self.k + self.a
        } else {
            4 * self.k + self.a
        }
    }
    fn added(&self) -> f64 {
        let k = self.k as f64;
        let m = self.m as f64;
        if self.tri {
            if self.diag() {
                (2.0 - SQRT_2) * k
            } else {
                (2.0 * SQRT_2 - 2.0) * k
            }
        } else if self.diag() {
            (4.0 - 2.0 * SQRT_2) * k + 2.0 * SQRT_2 * m
        } else {
            4.0 * (SQRT_2 - 1.0) * k + 2.0 * m
        }
    }
    /// Vertices from the base point p0 (on the base) to the point where the bump rejoins the base.
    fn pts(&self, p0: Pt) -> Vec<Pt> {
        let s = self.side;
        let up = (self.db as i32 + s + 8) as usize % 8;
        let dn = (self.db as i32 - s + 8) as usize % 8;
        if self.tri {
            let p1 = step(p0, up, self.k);
            let p2 = step(p1, dn, self.k);
            return vec![p0, p1, p2];
        }
        let leg_up = (self.db as i32 + 2 * s + 8) as usize % 8;
        let leg_dn = (self.db as i32 - 2 * s + 8) as usize % 8;
        let p1 = step(p0, up, self.k);
        let p2 = step(p1, leg_up, self.m);
        let p3 = step(p2, up, self.k);
        let p4 = step(p3, self.db, self.a);
        let p5 = step(p4, dn, self.k);
        let p6 = step(p5, leg_dn, self.m);
        let p7 = step(p6, dn, self.k);
        vec![p0, p1, p2, p3, p4, p5, p6, p7]
    }
}

/// Meander parameters of one base segment: chamfer, top / gap, leg range (steps), from the net's width and pitch.
#[derive(Clone, Copy, Debug)]
struct MParams {
    k: i64,
    a: i64,
    m_min: i64,
    m_cap: i64,
    tri_min: i64,
    tri_max: i64,
}

/// `fine`: the net is measured whole (no fromTo rule), so KiCad sums its tracks and a chamfer may be shorter than w
/// (w/2); fromTo nets keep every segment and every non-adjacent separation > w (the CN graph would take a shortcut).
fn mparams(diag: bool, w: i64, pitch: i64, amp: i64, fine: bool) -> MParams {
    let e = 2_000; // every segment and every non-adjacent separation > w (KiCad CN: no shortcut paths)
    let lc = if fine { (w / 2).max(20_000) } else { w + e };
    if diag {
        let k = lc;
        let a = ((pitch as f64 / SQRT_2).ceil() as i64 - k).max(((w + e) as f64 / SQRT_2).ceil() as i64);
        let m_min = ((w + e) as f64 / SQRT_2).ceil() as i64;
        let m_cap = ((amp as f64 / SQRT_2).floor() as i64 - k).max(m_min);
        MParams { k, a, m_min, m_cap, tri_min: w + e, tri_max: (amp as f64 * SQRT_2) as i64 }
    } else {
        let k = (lc as f64 / SQRT_2).ceil() as i64;
        let a = (pitch - 2 * k).max(w + e);
        let m_min = w + e;
        let m_cap = (amp - 2 * k).max(m_min);
        MParams { k, a, m_min, m_cap, tri_min: k, tri_max: amp }
    }
}

struct NetCtx {
    net: NetId,
    layer: LayerId,
    width: i64,
    pid: u32,
    own: Vec<(Shape, usize)>,
    gap: i64,
    /// short chamfers allowed (see `mparams`)
    fine: bool,
    /// deep pass: periods may start a chamfer from the base ends (else a pitch)
    deep: bool,
}

fn bump_ok(chk: &Checker, c: &NetCtx, pts: &[Pt], base_t: usize) -> bool {
    let skip: HashSet<usize> = [base_t].into_iter().collect();
    for k in 0..pts.len() - 1 {
        let (a, b) = (pts[k], pts[k + 1]);
        if !seg_ok(chk, c.pid, c.layer, a, b, c.net) {
            return false;
        }
    }
    // own net: the bump keeps `gap` from every other copper of the net (the base track is being replaced; its
    // neighbours at the base ends are tested too, so a bump next to a corner keeps clear of it)
    for k in 0..pts.len() - 1 {
        let cap = Shape::Capsule { a: pts[k], b: pts[k + 1], r: (c.width + 1) / 2 };
        if !own_clear(&c.own, &cap, c.gap, &skip, &[], 0) {
            return false;
        }
    }
    true
}

/// Bumps that fit on track `t` on side `side`: (base step offset, geometry at the largest legal amplitude).
fn plan_bumps(chk: &Checker, w: &Work, c: &NetCtx, t: usize, side: i32, pitch: i64, amp: i64) -> Vec<(i64, BumpGeo)> {
    let tr = &w.cur[t].t;
    let Some((db, n)) = dir_of(tr.a, tr.b) else { return vec![] };
    let diag = db % 2 == 1;
    let mp = mparams(diag, c.width, pitch, amp, c.fine);
    let ul = if diag { SQRT_2 } else { 1.0 };
    // keep a pitch from the base ends (pads, vias, corners); the deep pass only a chamfer
    let margin = if c.deep { mp.k } else { ((pitch as f64 / ul).ceil() as i64).max(mp.k) };
    let mut out = Vec::new();
    let geo0 = BumpGeo { db, side, k: mp.k, m: mp.m_min, a: mp.a, tri: false };
    let fp = geo0.footprint();
    let gap = mp.a;
    let mut s = margin;
    let dbg = debug_net() == Some(c.net);
    if dbg {
        eprintln!("DEBUG plan net {} track {} ({:?})-({:?}) dir {} n {} side {} pitch {} amp {} mp {:?}", c.net, t, tr.a, tr.b, db, n, side, pitch, amp, mp);
    }
    while s + fp + margin <= n {
        let p0 = step(tr.a, db, s);
        let mut g = geo0;
        if !bump_ok(chk, c, &g.pts(p0), t) {
            if dbg {
                let pts = g.pts(p0);
                let mut why = String::new();
                for k in 0..pts.len() - 1 {
                    let cf = chk.legal_segment(c.pid, c.layer, pts[k], pts[k + 1], c.net);
                    if !cf.is_empty() {
                        why = format!("seg {} {:?}", k, cf);
                        break;
                    }
                }
                if why.is_empty() {
                    why = "own-net gap".into();
                }
                eprintln!("   s {} fails at m_min: {}", s, why);
            }
            s += gap.max(1);
            continue;
        }
        g.m = mp.m_cap;
        if !bump_ok(chk, c, &g.pts(p0), t) {
            let (mut lo, mut hi) = (mp.m_min, mp.m_cap);
            while hi - lo > 5_000 {
                let mid = (lo + hi) / 2;
                g.m = mid;
                if bump_ok(chk, c, &g.pts(p0), t) {
                    lo = mid;
                } else {
                    hi = mid;
                }
            }
            g.m = lo;
        }
        if dbg {
            eprintln!("   s {} ok m {} (cap {})", s, g.m, mp.m_cap);
        }
        out.push((s, g));
        s += fp + gap;
    }
    out
}

/// Centred (two-sided) serpentine on one base segment, as KiCad draws its meanders by default: the turns alternate
/// sides and the legs between two turns cross the base. A narrow channel with a little room on both sides still takes
/// length this way (a one-sided bump needs 2k + m_min on one side; a serpentine turn needs 2 c0 on its side).
/// Turn j sits on side s0·(−1)^j with leg extent e[j] (leg steps beyond the chamfer level c0); one turn = a bump with
/// m = e[0]. The first and last legs start at the base, so their extent is 0 or at least m_min.
#[derive(Clone, Debug)]
struct Serp {
    /// start (base steps from the track's a end) and side of the first turn
    s: i64,
    s0: i32,
    /// legal maximum extent per turn, and the extent used
    emax: Vec<i64>,
    e: Vec<i64>,
}

#[derive(Clone, Copy, Debug)]
struct SerpP {
    db: usize,
    /// chamfer (steps of its own direction), flat top (base steps), chamfer level in leg steps = chamfer advance in
    /// base steps, shortest end leg, extent cap (leg steps)
    k: i64,
    a: i64,
    c0: i64,
    m_min: i64,
    e_cap: i64,
}

impl SerpP {
    fn new(db: usize, w: i64, pitch: i64, amp: i64, fine: bool) -> SerpP {
        let diag = db % 2 == 1;
        let mp = mparams(diag, w, pitch, amp, fine);
        // a diagonal base needs an even chamfer (an axis step rises half a diagonal leg step)
        let k = if diag { mp.k + (mp.k & 1) } else { mp.k };
        let c0 = if diag { k / 2 } else { k };
        let u = if diag { SQRT_2 } else { 1.0 };
        let e_cap = ((amp as f64 / u).floor() as i64 - 2 * c0).max(0);
        SerpP { db, k, a: mp.a, c0, m_min: mp.m_min, e_cap }
    }
    fn d(&self, o: i32) -> usize {
        (self.db as i32 + o).rem_euclid(8) as usize
    }
    /// base steps of a run of n turns
    fn footprint(&self, n: usize) -> i64 {
        2 * self.c0 + n as i64 * (2 * self.c0 + self.a)
    }
    fn end_e(&self, e: i64) -> i64 {
        if e < self.m_min {
            0
        } else {
            e
        }
    }
    /// The copper of a run from base point p0.
    fn pts(&self, p0: Pt, s0: i32, e: &[i64]) -> Vec<Pt> {
        let n = e.len();
        let side = |j: usize| if j % 2 == 0 { s0 } else { -s0 };
        let mut v = vec![p0];
        let mut p = step(p0, self.d(s0), self.k);
        v.push(p);
        if e[0] > 0 {
            p = step(p, self.d(2 * s0), e[0]);
            v.push(p);
        }
        for j in 0..n {
            let s = side(j);
            p = step(p, self.d(s), self.k);
            v.push(p);
            p = step(p, self.db, self.a);
            v.push(p);
            p = step(p, self.d(-s), self.k);
            v.push(p);
            if j + 1 < n {
                p = step(p, self.d(-2 * s), e[j] + 2 * self.c0 + e[j + 1]);
                v.push(p);
            } else {
                if e[j] > 0 {
                    p = step(p, self.d(-2 * s), e[j]);
                    v.push(p);
                }
                p = step(p, self.d(-s), self.k);
                v.push(p);
            }
        }
        simplify(v)
    }
    /// Length a run adds over its footprint.
    fn added(&self, s0: i32, e: &[i64]) -> f64 {
        let v = self.pts(Pt::new(0, 0), s0, e);
        let l: f64 = (0..v.len() - 1).map(|k| dist(v[k], v[k + 1])).sum();
        l - dist(v[0], *v.last().unwrap())
    }
    /// One turn alone for the legality test: its legs reach down to the base (the crossing legs are the union of two
    /// such halves), or start / end with the chamfer at the run's ends.
    fn piece(&self, pa: Pt, s: i64, j: usize, side: i32, e: i64, first: bool, last: bool) -> Vec<Pt> {
        let xl = s + self.c0 + j as i64 * (2 * self.c0 + self.a);
        let mut v = Vec::new();
        let mut p;
        if first {
            p = step(pa, self.db, s);
            v.push(p);
            p = step(p, self.d(side), self.k);
            v.push(p);
            if e > 0 {
                p = step(p, self.d(2 * side), e);
                v.push(p);
            }
        } else {
            p = step(pa, self.db, xl);
            v.push(p);
            p = step(p, self.d(2 * side), self.c0 + e);
            v.push(p);
        }
        p = step(p, self.d(side), self.k);
        v.push(p);
        p = step(p, self.db, self.a);
        v.push(p);
        p = step(p, self.d(-side), self.k);
        v.push(p);
        if last {
            if e > 0 {
                p = step(p, self.d(-2 * side), e);
                v.push(p);
            }
            p = step(p, self.d(-side), self.k);
            v.push(p);
        } else {
            p = step(p, self.d(-2 * side), self.c0 + e);
            v.push(p);
        }
        simplify(v)
    }
}

/// Drops repeated points and merges collinear consecutive segments.
fn simplify(v: Vec<Pt>) -> Vec<Pt> {
    let mut out: Vec<Pt> = Vec::with_capacity(v.len());
    for p in v {
        if out.last() == Some(&p) {
            continue;
        }
        if out.len() >= 2 {
            let (a, b) = (out[out.len() - 2], out[out.len() - 1]);
            if let (Some((d1, _)), Some((d2, _))) = (dir_of(a, b), dir_of(b, p)) {
                if d1 == d2 {
                    out.pop();
                }
            }
        }
        out.push(p);
    }
    out
}

/// Largest legal extent of serpentine turn j (None: not legal even at 0).
fn serp_emax(chk: &Checker, c: &NetCtx, sp: &SerpP, pa: Pt, t: usize, s: i64, j: usize, side: i32, first: bool, last: bool) -> Option<i64> {
    let ok = |e: i64| bump_ok(chk, c, &sp.piece(pa, s, j, side, e, first, last), t);
    if !ok(0) {
        return None;
    }
    if ok(sp.e_cap) {
        return Some(sp.e_cap);
    }
    let (mut lo, mut hi) = (0, sp.e_cap);
    while hi - lo > 5_000 {
        let mid = (lo + hi) / 2;
        if ok(mid) {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    Some(lo)
}

/// Serpentine runs that fit on track `t`: maximal runs of turns legal at the smallest extent, both first sides.
fn plan_serp(chk: &Checker, w: &Work, c: &NetCtx, t: usize, pitch: i64, amp: i64) -> Option<(SerpP, Vec<Serp>)> {
    let tr = &w.cur[t].t;
    let (db, n) = dir_of(tr.a, tr.b)?;
    let sp = SerpP::new(db, c.width, pitch, amp, c.fine);
    let ul = if db % 2 == 1 { SQRT_2 } else { 1.0 };
    let margin = if c.deep { sp.k } else { ((pitch as f64 / ul).ceil() as i64).max(sp.k) };
    let mut runs = Vec::new();
    for s0 in [1, -1] {
        let mut s = margin;
        while s + sp.footprint(1) + margin <= n {
            let mut em: Vec<i64> = Vec::new();
            loop {
                let j = em.len();
                if s + sp.footprint(j + 1) + margin > n {
                    break;
                }
                let side = if j % 2 == 0 { s0 } else { -s0 };
                match serp_emax(chk, c, &sp, tr.a, t, s, j, side, j == 0, false) {
                    Some(e) => em.push(e),
                    None => break,
                }
            }
            // the last turn closes to the base: drop turns until one closes legally
            while !em.is_empty() {
                let j = em.len() - 1;
                let side = if j % 2 == 0 { s0 } else { -s0 };
                match serp_emax(chk, c, &sp, tr.a, t, s, j, side, j == 0, true) {
                    Some(e) => {
                        em[j] = e;
                        break;
                    }
                    None => {
                        em.pop();
                    }
                }
            }
            if em.is_empty() {
                s += sp.a.max(1);
                continue;
            }
            let nt = em.len();
            runs.push(Serp { s, s0, e: em.clone(), emax: em });
            s += sp.footprint(nt) + sp.a;
        }
    }
    Some((sp, runs))
}

/// The extents a run uses under a common cap (end legs: 0 or at least m_min).
fn serp_capped(sp: &SerpP, r: &Serp, cap: i64) -> Vec<i64> {
    let n = r.emax.len();
    (0..n).map(|j| {
        let e = r.emax[j].min(cap);
        if j == 0 || j + 1 == n {
            sp.end_e(e)
        } else {
            e
        }
    }).collect()
}

/// Best non-overlapping serpentine runs, trimmed to add `need` (or as much as fits). Returns the runs and the plan.
fn serp_choose(chk: &Checker, c: &NetCtx, sp: &SerpP, pa: Pt, t: usize, runs: Vec<Serp>, need: f64) -> (Vec<Serp>, f64) {
    let mut runs = runs;
    for r in runs.iter_mut() {
        r.e = serp_capped(sp, r, i64::MAX);
    }
    runs.sort_by_key(|r| r.s + sp.footprint(r.emax.len()));
    let nc = runs.len();
    let mut dp = vec![0.0f64; nc + 1];
    let mut take = vec![false; nc + 1];
    let mut prev = vec![0usize; nc + 1];
    for i in 0..nc {
        let r = &runs[i];
        let p = runs[..i].iter().rposition(|q| q.s + sp.footprint(q.emax.len()) + sp.a <= r.s).map_or(0, |x| x + 1);
        prev[i + 1] = p;
        let with = dp[p] + sp.added(r.s0, &r.e);
        if with > dp[i] {
            dp[i + 1] = with;
            take[i + 1] = true;
        } else {
            dp[i + 1] = dp[i];
        }
    }
    let mut best: Vec<Serp> = Vec::new();
    let mut i = nc;
    while i > 0 {
        if take[i] {
            best.push(runs[i - 1].clone());
            i = prev[i];
        } else {
            i -= 1;
        }
    }
    best.reverse();
    let total = |b: &[Serp], cap: i64| -> f64 { b.iter().map(|r| sp.added(r.s0, &serp_capped(sp, r, cap))).sum() };
    if total(&best, i64::MAX) > need {
        // fewer turns while even the flattest serpentine overshoots (the new last turn must close legally)
        while !best.is_empty() && total(&best, 0) > need {
            let r = best.last_mut().unwrap();
            loop {
                r.emax.pop();
                r.e.pop();
                if r.emax.is_empty() {
                    break;
                }
                let j = r.emax.len() - 1;
                let side = if j % 2 == 0 { r.s0 } else { -r.s0 };
                if let Some(e) = serp_emax(chk, c, sp, pa, t, r.s, j, side, j == 0, true) {
                    r.emax[j] = e;
                    break;
                }
            }
            let empty = r.emax.is_empty();
            if empty {
                best.pop();
            }
        }
        // the lowest common cap that reaches `need`
        let hi0 = best.iter().flat_map(|r| r.emax.iter().copied()).max().unwrap_or(0);
        if total(&best, hi0) > need {
            let (mut lo, mut hi) = (0i64, hi0);
            while hi - lo > 1 {
                let mid = (lo + hi) / 2;
                if total(&best, mid) >= need {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            let cap = if total(&best, lo) >= need { lo } else { hi };
            for r in best.iter_mut() {
                r.e = serp_capped(sp, r, cap);
            }
        } else {
            for r in best.iter_mut() {
                r.e = serp_capped(sp, r, i64::MAX);
            }
        }
    }
    let planned: f64 = best.iter().map(|r| sp.added(r.s0, &r.e)).sum();
    (best, planned)
}

fn debug_net() -> Option<NetId> {
    static D: std::sync::OnceLock<Option<NetId>> = std::sync::OnceLock::new();
    *D.get_or_init(|| std::env::var("PCBR_TUNE_DEBUG_NET").ok().and_then(|s| s.parse().ok()))
}

/// Inserts meanders adding `need` (nm) on track `t` (or as much as fits); returns (added, bumps, new tracks).
#[allow(clippy::too_many_arguments)]
fn meander_track(chk: &mut Checker, w: &mut Work, net: NetId, t: usize, need: f64, pitch: i64, amp: i64, gap_w: f64, fine: bool, deep: bool) -> (f64, usize, Vec<usize>) {
    let tr = w.cur[t].t.clone();
    let Some((db, n)) = dir_of(tr.a, tr.b) else { return (0.0, 0, vec![]) };
    let pid = w.synth_profile(chk, net, tr.width);
    let ctx = NetCtx { net, layer: tr.layer, width: tr.width, pid, own: own_shapes(&chk.board, w, net, tr.layer), gap: ((tr.width as f64) * gap_w) as i64, fine, deep };
    let diag = db % 2 == 1;
    let mp = mparams(diag, tr.width, pitch, amp, fine);
    // small remainder: one triangular bump (45° out, 90° apex, 45° back)
    let tri_geo = |h: i64| BumpGeo { db, side: 1, k: h, m: 0, a: 0, tri: true };
    // bumps of both sides, then the best non-overlapping set (weighted interval scheduling; consecutive bumps keep the
    // leg gap `a` between them)
    let mut cands: Vec<(i64, BumpGeo)> = Vec::new();
    for side in [1, -1] {
        cands.extend(plan_bumps(chk, w, &ctx, t, side, pitch, amp));
    }
    cands.sort_by_key(|(s, g)| s + g.footprint());
    let nc = cands.len();
    let mut dp = vec![0.0f64; nc + 1];
    let mut take = vec![false; nc + 1];
    let mut prev = vec![0usize; nc + 1];
    for c in 0..nc {
        let (s, g) = &cands[c];
        // last candidate that ends a gap before this one starts
        let p = cands[..c].iter().rposition(|(s2, g2)| s2 + g2.footprint() + mp.a <= *s).map_or(0, |x| x + 1);
        prev[c + 1] = p;
        let with = dp[p] + g.added();
        if with > dp[c] {
            dp[c + 1] = with;
            take[c + 1] = true;
        } else {
            dp[c + 1] = dp[c];
        }
    }
    let mut best: Vec<(i64, BumpGeo)> = Vec::new();
    let mut c = nc;
    while c > 0 {
        if take[c] {
            best.push(cands[c - 1]);
            c = prev[c];
        } else {
            c -= 1;
        }
    }
    best.reverse();
    // one-sided bumps short of the need: a centred serpentine, if it adds more here
    let bump_val = dp[nc];
    if bump_val < need - 1000.0 {
        if let Some((sp, runs)) = plan_serp(chk, w, &ctx, t, pitch, amp) {
            if !runs.is_empty() {
                let (sel, planned) = serp_choose(chk, &ctx, &sp, tr.a, t, runs, need);
                if planned > bump_val + 1000.0 {
                    let mut poly: Vec<Pt> = vec![tr.a];
                    let mut ok = true;
                    for r in &sel {
                        let p0 = step(tr.a, db, r.s);
                        let pts = sp.pts(p0, r.s0, &r.e);
                        // exact check of the whole run (the plan tested each turn alone)
                        if !bump_ok(chk, &ctx, &pts, t) {
                            ok = false;
                            break;
                        }
                        if *poly.last().unwrap() != p0 {
                            poly.push(p0);
                        }
                        poly.extend_from_slice(&pts[1..]);
                    }
                    if ok {
                        if *poly.last().unwrap() != tr.b {
                            poly.push(tr.b);
                        }
                        let nturn: usize = sel.iter().map(|r| r.e.len()).sum();
                        let info = format!("serp {:?}", sel.iter().map(|r| (r.s, r.s0, r.e.clone())).collect::<Vec<_>>());
                        return commit_poly(chk, w, net, t, &tr, simplify(poly), planned, nturn, need, info);
                    } else if debug_net() == Some(net) {
                        eprintln!("DEBUG serp net {} track {}: whole-run check failed", net, t);
                    }
                }
            }
        }
    }
    let mut chosen: Vec<(i64, BumpGeo)> = Vec::new();
    let min_trap = BumpGeo { db, side: 1, k: mp.k, m: mp.m_min, a: mp.a, tri: false }.added();
    if need < min_trap {
        // one triangle of the right height somewhere on the segment
        let ul = if diag { SQRT_2 } else { 1.0 };
        let per = tri_geo(1).added();
        let h = (need / per).round() as i64;
        if h >= mp.tri_min && h <= mp.tri_max {
            let margin = ((pitch as f64 / ul).ceil() as i64).max(mp.k);
            'outer: for side in [1, -1] {
                let mut g = tri_geo(h);
                g.side = side;
                let fp = g.footprint();
                let mut s = margin;
                while s + fp + margin <= n {
                    if bump_ok(chk, &ctx, &g.pts(step(tr.a, db, s)), t) {
                        chosen.push((s, g));
                        break 'outer;
                    }
                    s += (fp / 2).max(1);
                }
            }
        }
    } else {
        // spread the length over all bumps at the lowest common leg cap m* (short bumps leave the shared space between
        // parallel traces to the neighbours too, as a human does); if even the smallest bumps overshoot, use fewer
        let at = |b: &[(i64, BumpGeo)], cap: i64| -> f64 { b.iter().map(|(_, g)| BumpGeo { m: g.m.min(cap).max(mp.m_min), ..*g }.added()).sum() };
        let full = at(&best, i64::MAX);
        if full > need && at(&best, mp.m_min) < need {
            let (mut lo, mut hi) = (mp.m_min, best.iter().map(|(_, g)| g.m).max().unwrap_or(mp.m_min));
            while hi - lo > 1_000 {
                let mid = (lo + hi) / 2;
                if at(&best, mid) >= need {
                    hi = mid;
                } else {
                    lo = mid;
                }
            }
            for (_, g) in best.iter_mut() {
                g.m = g.m.min(hi).max(mp.m_min);
            }
        } else if full > need {
            for (_, g) in best.iter_mut() {
                g.m = mp.m_min;
            }
        }
        let mut acc = 0.0;
        for (s, g) in best {
            if acc >= need {
                break;
            }
            acc += g.added();
            chosen.push((s, g));
        }
        // trim from the last period backwards until the sum is `need`
        let mut excess = acc - need;
        let beta = if diag { 2.0 * SQRT_2 } else { 2.0 };
        let mut i = chosen.len();
        while excess > 0.5 && i > 0 {
            i -= 1;
            let g = &mut chosen[i].1;
            let can = (g.m - mp.m_min) as f64 * beta;
            if can >= excess {
                let dm = (excess / beta).round() as i64;
                g.m -= dm;
                excess -= dm as f64 * beta;
                break;
            }
            g.m = mp.m_min;
            excess -= can;
        }
        if excess > 0.5 && !chosen.is_empty() {
            // even the smallest periods overshoot: drop the last one and close with a triangle
            let last = chosen.pop().unwrap();
            let have: f64 = chosen.iter().map(|(_, g)| g.added()).sum();
            let rem = need - have;
            let per = tri_geo(1).added();
            let h = (rem / per).round() as i64;
            if h >= mp.tri_min && h <= mp.tri_max {
                let mut g = tri_geo(h);
                g.side = last.1.side;
                // the triangle must fit on the base where the dropped period was (a tall one is wider than a period)
                if last.0 + g.footprint() + mp.k <= n && bump_ok(chk, &ctx, &g.pts(step(tr.a, db, last.0)), t) {
                    chosen.push((last.0, g));
                }
            }
        }
    }
    if chosen.is_empty() {
        return (0.0, 0, vec![]);
    }
    // the polyline: base pieces between the bumps
    let mut poly: Vec<Pt> = vec![tr.a];
    for (s, g) in &chosen {
        let p0 = step(tr.a, db, *s);
        let pts = g.pts(p0);
        if *poly.last().unwrap() != p0 {
            poly.push(p0);
        }
        poly.extend_from_slice(&pts[1..]);
    }
    if *poly.last().unwrap() != tr.b {
        poly.push(tr.b);
    }
    // exact check of the final copper, period by period (the plan tested each period alone)
    for (s, g) in &chosen {
        if !bump_ok(chk, &ctx, &g.pts(step(tr.a, db, *s)), t) {
            return (0.0, 0, vec![]);
        }
    }
    let planned: f64 = chosen.iter().map(|(_, g)| g.added()).sum();
    let info = format!("bumps {:?}", chosen.iter().map(|(s, g)| (*s, g.side, g.k, g.m, g.a, g.tri)).collect::<Vec<_>>());
    let nb = chosen.len();
    let _ = n;
    commit_poly(chk, w, net, t, &tr, poly, planned, nb, need, info)
}

/// Replaces track `t` by the polyline `poly` (same ends, layer, width) if its copper adds what the plan says.
#[allow(clippy::too_many_arguments)]
fn commit_poly(chk: &mut Checker, w: &mut Work, net: NetId, t: usize, tr: &Track, poly: Vec<Pt>, planned: f64, nb: usize, need: f64, info: String) -> (f64, usize, Vec<usize>) {
    let before = dist(tr.a, tr.b);
    // every piece against the meander copper of other nets, the base pieces too: a base track revived by a roll-back
    // is not tested, and another net's bump may have reached its line meanwhile (the base pieces' conflicts with the
    // input copper are the human's own, kept as they are)
    let pid = w.synth_profile(chk, net, tr.width);
    for k in 0..poly.len() - 1 {
        if poly[k] == poly[k + 1] {
            continue;
        }
        let cf = chk.legal_segment(pid, tr.layer, poly[k], poly[k + 1], net);
        let hit = cf.iter().any(|c| match c {
            Conflict::Routed(id, _) => w.cur.iter().any(|x| x.alive && x.id == *id && x.t.flags.contains('M')),
            _ => false,
        });
        if hit {
            if debug_on() {
                eprintln!("DEBUG meander net {} track {}: piece {} meets meander copper, skipped ({})", net, t, k, info);
            }
            return (0.0, 0, vec![]);
        }
    }
    // the copper must add what the plan says (guards against a period that leaves the base)
    let poly_len: f64 = (0..poly.len() - 1).map(|k| dist(poly[k], poly[k + 1])).sum();
    if (poly_len - before - planned).abs() > 1000.0 {
        if debug_on() {
            eprintln!("DEBUG meander net {} track {}: plan {:.0} != copper {:.0}, skipped ({})", net, t, planned, poly_len - before, info);
        }
        return (0.0, 0, vec![]);
    }
    w.remove_track(chk, t);
    let mut new_t = Vec::new();
    let mut after = 0.0;
    // pieces on the line of an input track (or of such a piece) inherit its conflicts with the input copper
    let inherit = t < w.n_input || w.base_pieces.contains(&t);
    let on_line = |p: Pt| ((tr.b.x - tr.a.x) as i128) * ((p.y - tr.a.y) as i128) - ((tr.b.y - tr.a.y) as i128) * ((p.x - tr.a.x) as i128) == 0;
    for k in 0..poly.len() - 1 {
        if poly[k] == poly[k + 1] {
            continue;
        }
        let i = w.add_track(chk, net, tr.layer, tr.width, poly[k], poly[k + 1], "M");
        if inherit && on_line(poly[k]) && on_line(poly[k + 1]) {
            w.base_pieces.insert(i);
            // a piece of human copper stays human copper (KiCad's epsilon, DRC width window): its small deficits
            // are the human's (H02: 157 um track 0.1-0.5 um short of a via)
            if tr.flags.contains('H') && !w.cur[i].t.flags.contains('H') {
                w.cur[i].t.flags = format!("H{}", w.cur[i].t.flags);
                w.cur[i].t.pid = -1;
            }
        }
        new_t.push(i);
        after += dist(poly[k], poly[k + 1]);
    }
    if let Some(log) = w.seclog.as_mut() {
        log.push((net, vec![t], new_t.clone(), after - before));
    }
    if debug_net() == Some(net) {
        eprintln!("DEBUG meander net {} track {} need {:.0} periods {} planned {:.0} actual {:.0} {}", net, t, need, nb, planned, after - before, info);
    }
    (after - before, nb, new_t)
}

// ------------------------------------------------------------------------------------------------ detour tuning (R6)

/// Move legality on a fine local lattice for the detour searches (C's A* `Oracle`):
/// - the checker against the other nets per node (a move is legal when both its nodes are; the pitch is a fraction
///   of the clearance, and the path found is tested piece by piece before it is committed);
/// - the net's own copper at the own-net gap, except the replaced track, with items touching a section end allowed
///   near that end;
/// - in the second search, the first leg at the own-net gap, except near the waypoint.
struct DetourOracle<'a> {
    chk: &'a Checker,
    lat: &'a Lattice,
    pid: u32,
    layer: LayerId,
    net: NetId,
    r: i64,
    own: &'a [(Shape, usize)],
    skip: &'a HashSet<usize>,
    gap: i64,
    ends: Vec<(Pt, f64)>,
    leg: Vec<Shape>,
    junction: Option<(Pt, f64)>,
    /// per node: 0 not tested, 1 legal, 2 not
    node_ok: Vec<u8>,
    /// the replaced track's line P..Q'' (its nodes are legal: that copper is there now, with the human's conflicts)
    base: (Pt, Pt),
    /// the other leg's end (a leg must not pass the end the other leg comes back to)
    avoid: Option<Shape>,
    /// moves refused: (by the checker, by the own-net gap)
    fails: (usize, usize),
}

impl DetourOracle<'_> {
    fn node_legal(&mut self, n: u32) -> bool {
        let v = self.node_ok[n as usize];
        if v != 0 {
            return v == 1;
        }
        let q = self.lat.node_pos(n);
        let (p0, p1) = self.base;
        let on_base = ((p1.x - p0.x) as i128) * ((q.y - p0.y) as i128) == ((p1.y - p0.y) as i128) * ((q.x - p0.x) as i128)
            && q.x >= p0.x.min(p1.x)
            && q.x <= p0.x.max(p1.x)
            && q.y >= p0.y.min(p1.y)
            && q.y <= p0.y.max(p1.y);
        let ok = on_base || seg_ok(self.chk, self.pid, self.layer, q, Pt::new(q.x + 1, q.y), self.net);
        self.node_ok[n as usize] = if ok { 1 } else { 2 };
        ok
    }

    fn ok(&mut self, from: u32, to: u32, _k: usize) -> bool {
        let a = self.lat.node_pos(from);
        let b = self.lat.node_pos(to);
        if !self.node_legal(from) || !self.node_legal(to) {
            self.fails.0 += 1;
            return false;
        }
        let cap = Shape::Capsule { a, b, r: self.r };
        // near an end, the net's copper around that end (the chain the track continues) is allowed
        let allow: Vec<Pt> = self.ends.iter().filter(|(p, rr)| dist(*p, a) <= *rr || dist(*p, b) <= *rr).map(|(p, _)| *p).collect();
        let allow_r = self.ends.iter().map(|e| e.1).fold(0.0, f64::max) as i64;
        if !own_clear(self.own, &cap, self.gap, self.skip, &allow, allow_r) {
            self.fails.1 += 1;
            return false;
        }
        if self.avoid.as_ref().is_some_and(|s| !shape_ge(&cap, s, self.gap)) {
            self.fails.1 += 1;
            return false;
        }
        if !self.leg.is_empty() {
            let near_j = self.junction.is_some_and(|(p, rr)| dist(p, a) <= rr || dist(p, b) <= rr);
            if !near_j && self.leg.iter().any(|s| !shape_ge(&cap, s, self.gap)) {
                return false;
            }
        }
        true
    }
}

impl Oracle for DetourOracle<'_> {
    fn seg(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)> {
        if self.ok(from, to, k) {
            Some((self.pid, 0))
        } else {
            None
        }
    }
    fn via(&mut self, _from: u32, _to: u32) -> Option<u16> {
        None
    }
}

/// Shortest legal distance (pitch units) from `src` to every node of a one-layer local lattice, and the direction of
/// the last move into each node (8 = none).
fn lat_dist(lat: &Lattice, orc: &mut DetourOracle, src: u32) -> (Vec<f32>, Vec<u8>) {
    let n = lat.nxy() as usize;
    let mut d = vec![f32::MAX; n];
    let mut dir = vec![8u8; n];
    let mut heap = std::collections::BinaryHeap::new();
    d[src as usize] = 0.0;
    heap.push((std::cmp::Reverse(0f32.to_bits()), src));
    while let Some((std::cmp::Reverse(db), u)) = heap.pop() {
        let du = f32::from_bits(db);
        if du > d[u as usize] {
            continue;
        }
        for k in 0..8 {
            let Some(v) = lat.step(u, k) else { continue };
            let nd = du + DIR_LEN[k];
            if nd < d[v as usize] && orc.ok(u, v, k) {
                d[v as usize] = nd;
                dir[v as usize] = k as u8;
                heap.push((std::cmp::Reverse(nd.to_bits()), v));
            }
        }
    }
    (d, dir)
}

/// One leg with C's A* (exact direction states: 45° turns cheap, 90° dearer, no 135° turns).
fn lat_leg(lat: &Lattice, orc: &mut DetourOracle, astar: &mut Astar, hist: &[f32], from: u32, to: u32) -> Option<Vec<Pt>> {
    let (tx, ty) = lat.xy_of(to);
    let spec = Spec {
        sources: &[Endpoint { node: from, cost: 0.0, tag: 0 }],
        targets: &[Endpoint { node: to, cost: 0.0, tag: 0 }],
        hboxes: &[(tx as i64, ty as i64, tx as i64, ty as i64)],
        strict: true,
        pres_fac: 0.0,
        hist,
        via_cost: None,
        via_layers: &[],
        window: (0, 0, lat.nx as i64 - 1, lat.ny as i64 - 1),
        max_pops: lat.len() * 9,
        hweight: 1.0,
        guide: None,
        via_chain: false,
    };
    let f = astar.search(lat, &spec, orc)?;
    Some(f.nodes.iter().map(|&n| lat.node_pos(n)).collect())
}

/// Sets `val` on the nodes within `rad` of the polyline (returns the nodes set, to clear them afterwards).
fn mark_near(lat: &Lattice, path: &[Pt], rad: i64, val: f32, hist: &mut [f32]) -> Vec<u32> {
    let mut set = Vec::new();
    let p = lat.pitch;
    for k in 0..path.len().saturating_sub(1) {
        let (a, b) = (path[k], path[k + 1]);
        let bb = BBox::of_seg(a, b).inflate(rad);
        let (ix0, iy0) = (lat.floor_ix(bb.x0).max(0), lat.floor_iy(bb.y0).max(0));
        let (ix1, iy1) = ((lat.floor_ix(bb.x1) + 1).min(lat.nx as i64 - 1), (lat.floor_iy(bb.y1) + 1).min(lat.ny as i64 - 1));
        let (dx, dy) = ((b.x - a.x) as f64, (b.y - a.y) as f64);
        let l2 = dx * dx + dy * dy;
        for iy in iy0..=iy1 {
            for ix in ix0..=ix1 {
                let q = Pt::new(lat.origin.x + ix * p, lat.origin.y + iy * p);
                let t = if l2 > 0.0 { (((q.x - a.x) as f64 * dx + (q.y - a.y) as f64 * dy) / l2).clamp(0.0, 1.0) } else { 0.0 };
                let (cx, cy) = (a.x as f64 + t * dx - q.x as f64, a.y as f64 + t * dy - q.y as f64);
                if cx * cx + cy * cy <= (rad as f64) * (rad as f64) {
                    let n = lat.node(0, ix as u32, iy as u32);
                    if hist[n as usize] != val {
                        hist[n as usize] = val;
                        set.push(n);
                    }
                }
            }
        }
    }
    set
}

/// The two legs of a detour loop P → W → Q'' (no shared corridor: the second leg keeps the own-net gap from the first,
/// except near W). The shortest first leg often cuts off the second's way back, so three tries:
/// - 0: the shortest first leg, then the second;
/// - 1: the second leg's own shortest path is found first and made dear for the first leg (C's A* history cost);
/// - 2: the same the other way round (the second leg avoids the first's shortest path, the first then avoids it).
#[allow(clippy::too_many_arguments)]
fn loop_legs(lat: &Lattice, orc: &mut DetourOracle, astar: &mut Astar, hist0: &[f32], hist: &mut [f32], s: u32, wn: u32, q: u32, mode: u8, rad: i64, jr: f64, end_p: &Shape, end_q: &Shape) -> Option<(Vec<Pt>, Vec<Pt>)> {
    let r = orc.r;
    let caps = |v: &[Pt]| -> Vec<Shape> { (0..v.len().saturating_sub(1)).map(|k| Shape::Capsule { a: v[k], b: v[k + 1], r }).collect() };
    let wp = lat.node_pos(wn);
    // a leg P -> W keeps clear of Q'' (and of the piece Q'' -> Q), a leg W -> Q'' of P
    let leg = |orc: &mut DetourOracle, astar: &mut Astar, h: &[f32], first: bool| -> Option<Vec<Pt>> {
        orc.avoid = Some(if first { end_q.clone() } else { end_p.clone() });
        let f0 = orc.fails;
        let v = if first { lat_leg(lat, orc, astar, h, s, wn) } else { lat_leg(lat, orc, astar, h, wn, q) };
        if v.is_none() && debug_net() == Some(orc.net) {
            eprintln!("DEBUG detour leg {} mode {} with other leg {}: none (refused now {:?})", if first { "P-W" } else { "W-Q" }, mode, !orc.leg.is_empty(), (orc.fails.0 - f0.0, orc.fails.1 - f0.1));
        }
        orc.avoid = None;
        v
    };
    orc.leg.clear();
    orc.junction = None;
    const DEAR: f32 = 30.0;
    let res = match mode {
        0 => {
            let l1 = leg(orc, astar, hist0, true)?;
            orc.leg = caps(&l1);
            orc.junction = Some((wp, jr));
            let l2 = leg(orc, astar, hist0, false);
            l2.map(|l2| (l1, l2))
        }
        1 => {
            let b = leg(orc, astar, hist0, false)?;
            let set = mark_near(lat, &b, rad, DEAR, hist);
            let l1 = leg(orc, astar, hist, true);
            for n in set {
                hist[n as usize] = 0.0;
            }
            let l1 = l1?;
            orc.leg = caps(&l1);
            orc.junction = Some((wp, jr));
            let l2 = leg(orc, astar, hist0, false);
            l2.map(|l2| (l1, l2))
        }
        _ => {
            let a = leg(orc, astar, hist0, true)?;
            let set = mark_near(lat, &a, rad, DEAR, hist);
            let l2 = leg(orc, astar, hist, false);
            for n in set {
                hist[n as usize] = 0.0;
            }
            let l2 = l2?;
            orc.leg = caps(&l2);
            orc.junction = Some((wp, jr));
            let l1 = leg(orc, astar, hist0, true);
            l1.map(|l1| (l1, l2))
        }
    };
    orc.leg.clear();
    orc.junction = None;
    res
}

/// Detour of track `t` (ARCH R6). The track P–Q is replaced by a loop P → W → Q through a waypoint W in the free space
/// around it, on a 20 um local lattice (free corridors one track wide are often narrower than any coarser pitch;
/// H15 CA1_A: 20 um of slack):
/// - distance maps from both ends give every node's detour length and the side it is reached from;
/// - waypoints are nodes both maps reach head-on (a loop around an island), the detour adding closest to `need` and at
///   most `need_max` first;
/// - the legs are found with C's A* (`loop_legs`), the second keeping the own-net gap from the first, and the path
///   is tested piece by piece with the checker before it is committed (fromTo nets: every piece longer than w).
/// Returns (added, 1, new tracks), or nothing.
#[allow(clippy::too_many_arguments)]
fn detour_track(chk: &mut Checker, w: &mut Work, net: NetId, t: usize, need: f64, need_max: f64, gap_w: f64, fine: bool) -> (f64, usize, Vec<usize>) {
    let none = (0.0, 0, vec![]);
    let tr = w.cur[t].t.clone();
    let Some((db, n)) = dir_of(tr.a, tr.b) else { return none };
    let pid = w.synth_profile(chk, net, tr.width);
    let cls = chk.board.nets[net as usize].cls;
    let clr = chk.board.track_rule(cls, tr.layer, &Shape::Capsule { a: tr.a, b: tr.b, r: (tr.width + 1) / 2 }).map_or(tr.width, |r| r.clr);
    let e = 2_000;
    // a fine lattice: the free corridors (often the human's own detour, one track wide) are rarely on a coarse one
    let _ = clr;
    let p = 20_000;
    let m = n / p;
    if m < 1 {
        return none;
    }
    let pa = tr.a;
    let qq = step(tr.a, db, m * p);
    let rad = (need / 2.0 + 1.0e6).clamp(1.0e6, 6.0e6) as i64;
    let bb = BBox::of_seg(tr.a, tr.b).inflate(rad);
    let ox = pa.x - (pa.x - bb.x0 + p - 1) / p * p;
    let oy = pa.y - (pa.y - bb.y0 + p - 1) / p * p;
    let nx = ((bb.x1 - ox) / p + 1) as u32;
    let ny = ((bb.y1 - oy) / p + 1) as u32;
    let lat = Lattice { origin: Pt::new(ox, oy), pitch: p, nx, ny, nl: 1 };
    let node_of = |q: Pt| lat.node(0, ((q.x - ox) / p) as u32, ((q.y - oy) / p) as u32);
    let (s_node, q_node) = (node_of(pa), node_of(qq));
    let own = own_shapes(&chk.board, w, net, tr.layer);
    let skip: HashSet<usize> = [t].into_iter().collect();
    let gap = ((tr.width as f64) * gap_w) as i64;
    let l0 = dist(tr.a, tr.b);
    let tail = dist(qq, tr.b);
    // directions of the net's other tracks at the two ends (the detour must not fold back over them)
    let nbr_dirs = |p: Pt| -> Vec<usize> {
        w.tracks_of(net)
            .into_iter()
            .filter(|&i| i != t && w.cur[i].t.layer == tr.layer)
            .filter_map(|i| {
                let c = &w.cur[i].t;
                if c.a == p {
                    dir_of(p, c.b).map(|x| x.0)
                } else if c.b == p {
                    dir_of(p, c.a).map(|x| x.0)
                } else {
                    None
                }
            })
            .collect()
    };
    let (nd_a, nd_b) = (nbr_dirs(tr.a), nbr_dirs(tr.b));
    let mut orc = DetourOracle {
        chk: &*chk,
        lat: &lat,
        pid,
        layer: tr.layer,
        net,
        r: (tr.width + 1) / 2,
        own: &own,
        skip: &skip,
        gap,
        ends: vec![(pa, (tr.width + gap + 2 * p) as f64), (tr.b, (tr.width + gap + 2 * p) as f64 + tail)],
        leg: Vec::new(),
        junction: None,
        node_ok: vec![0; lat.nxy() as usize],
        base: (pa, qq),
        avoid: None,
        fails: (0, 0),
    };
    let (dp, dirp) = lat_dist(&lat, &mut orc, s_node);
    let (dq, dirq) = lat_dist(&lat, &mut orc, q_node);
    if let Ok(dir) = std::env::var("PCBR_TUNE_DETOUR_DUMP") {
        if debug_net() == Some(net) {
            let mut s = String::new();
            for i in 0..lat.nxy() {
                if dp[i as usize] < f32::MAX || dq[i as usize] < f32::MAX {
                    let q = lat.node_pos(i);
                    let _ = writeln!(s, "{} {} {} {}", q.x, q.y, dp[i as usize], dq[i as usize]);
                }
            }
            let _ = std::fs::write(format!("{}/reach_{}_{}.txt", dir, net, t), s);
        }
    }
    if dq[s_node as usize] == f32::MAX {
        if debug_net() == Some(net) {
            eprintln!("DEBUG detour net {} track {} {:?}-{:?}: ends not connected (P legal {} Q'' legal {}, reach {} / {})", net, t, tr.a, tr.b, orc.node_legal(s_node), orc.node_legal(q_node),
                dp.iter().filter(|&&d| d < f32::MAX).count(), dq.iter().filter(|&&d| d < f32::MAX).count());
        }
        return none;
    }
    // candidate waypoints by the length their detour adds (lower bound: the legs may not share a corridor). Only
    // nodes the two shortest-path trees reach head-on (arrival directions 135-180 degrees apart): there the two legs
    // come from different sides (a loop around an island); a node reached twice from the same side lies in a
    // corridor both legs would have to share
    let pf = p as f64;
    let head_on = |i: u32| {
        let (a, b) = (dirp[i as usize], dirq[i as usize]);
        a < 8 && b < 8 && matches!((b + 8 - a) % 8, 3..=5)
    };
    let mut cand: Vec<(f64, u32)> = (0..lat.nxy())
        .filter(|&i| dp[i as usize] < f32::MAX && dq[i as usize] < f32::MAX && head_on(i))
        .map(|i| ((dp[i as usize] + dq[i as usize]) as f64 * pf + tail - l0, i))
        .filter(|&(a, _)| a > 0.25 * need.min(need_max) && a <= need_max)
        .collect();
    cand.sort_by(|x, y| (x.0 - need).abs().partial_cmp(&(y.0 - need).abs()).unwrap());
    let mut astar = Astar::new(lat.len(), true);
    let hist = vec![0f32; lat.len()];
    let mut hist_m = vec![0f32; lat.len()];
    let rr = (tr.width + 1) / 2;
    let end_p = Shape::Circle { c: pa, r: rr };
    let end_q = Shape::Capsule { a: qq, b: tr.b, r: rr };
    let dbg = debug_net() == Some(net);
    if dbg {
        let reach = dp.iter().filter(|&&d| d < f32::MAX).count();
        let best = (0..lat.nxy()).filter(|&i| dp[i as usize] < f32::MAX && dq[i as usize] < f32::MAX).map(|i| (dp[i as usize] + dq[i as usize]) as f64 * pf + tail - l0).fold(0.0, f64::max);
        eprintln!("DEBUG detour net {} track {} {:?}-{:?} len {:.0} pitch {} lattice {}x{} reach {} best {:.0} cand {} need {:.0} max {:.0} refused {:?}", net, t, tr.a, tr.b, l0, p, nx, ny, reach, best, cand.len(), need, need_max, orc.fails);
    }
    let (mut f1, mut f2, mut fs) = (0, 0, 0);
    // waypoints spread out: neighbouring nodes give the same loop and fail the same way
    let spread = (4 * tr.width).max(250_000) as f64;
    let mut tried: Vec<Pt> = Vec::new();
    for &(est, wn) in cand.iter() {
        let wp = lat.node_pos(wn);
        if tried.len() >= 12 {
            break;
        }
        if tried.iter().any(|&q| dist(q, wp) < spread) {
            continue;
        }
        tried.push(wp);
        if dp[wn as usize] == f32::MAX {
            f1 += 1;
            continue;
        }
        for mode in 0..3u8 {
        let Some((leg1, leg2)) = loop_legs(&lat, &mut orc, &mut astar, &hist, &mut hist_m, s_node, wn, q_node, mode, tr.width + gap, (tr.width + gap) as f64 + 2.0 * pf, &end_p, &end_q) else {
            f2 += 1;
            if dbg {
                eprintln!("DEBUG detour net {} W {:?} est {:.0} mode {}: no loop", net, wp, est, mode);
            }
            continue;
        };
        let mut poly: Vec<Pt> = leg1.clone();
        poly.extend_from_slice(&leg2[1..]);
        if qq != tr.b {
            poly.push(tr.b);
        }
        let poly = simplify(poly);
        if poly.len() < 3 {
            continue;
        }
        // no reversal or 135° turn, and parallel non-adjacent pieces clear of each other (no copper doubling back);
        // at the ends, no acute angle with the net's other tracks
        let acute = |d: Option<(usize, i64)>, nd: &[usize]| d.is_none_or(|(d, _)| nd.iter().any(|&n| matches!((d + 8 - n) % 8, 0 | 1 | 7)));
        let k = poly.len() - 1;
        let mut bad = acute(dir_of(poly[0], poly[1]), &nd_a) || acute(dir_of(poly[k], poly[k - 1]), &nd_b);
        for k in 0..poly.len().saturating_sub(2) {
            let (Some((d1, _)), Some((d2, _))) = (dir_of(poly[k], poly[k + 1]), dir_of(poly[k + 1], poly[k + 2])) else {
                bad = true;
                break;
            };
            if matches!((d2 + 8 - d1) % 8, 3 | 4 | 5) {
                bad = true;
                break;
            }
        }
        let caps: Vec<Shape> = (0..poly.len() - 1).map(|k| Shape::Capsule { a: poly[k], b: poly[k + 1], r: (tr.width + 1) / 2 }).collect();
        let plens: Vec<f64> = (0..poly.len() - 1).map(|k| dist(poly[k], poly[k + 1])).collect();
        // fromTo nets: every piece longer than w (KiCad's path search takes shortcuts between overlapping pieces)
        if !fine && plens.iter().any(|&l| l < (tr.width + e) as f64) {
            bad = true;
        }
        'pairs: for i in 0..caps.len() {
            let mut between = 0.0;
            for j in i + 2..caps.len() {
                between += plens[j - 1];
                // two pieces around one short piece: only a U-turn (opposite directions) folds copper onto itself;
                // pieces further apart along the path must not touch (pieces of one corner may)
                let parallel = j == i + 2 && {
                    let (d1, d2) = (dir_of(poly[i], poly[i + 1]).map(|x| x.0), dir_of(poly[j], poly[j + 1]).map(|x| x.0));
                    matches!((d1, d2), (Some(a), Some(b)) if (a + 4) % 8 == b)
                };
                let far = j > i + 2 && between > 2.0 * tr.width as f64;
                if (far || parallel) && !shape_ge(&caps[i], &caps[j], e) {
                    bad = true;
                    break 'pairs;
                }
            }
        }
        if bad {
            fs += 1;
            continue;
        }
        let plen: f64 = plens.iter().sum();
        let added = plen - l0;
        if added <= 1000.0 || added > need_max + 1000.0 {
            continue;
        }
        // the exact test of every piece off the track's line (the search tested nodes)
        let on_line = |q: Pt| ((tr.b.x - tr.a.x) as i128) * ((q.y - tr.a.y) as i128) - ((tr.b.y - tr.a.y) as i128) * ((q.x - tr.a.x) as i128) == 0;
        if (0..poly.len() - 1).any(|k| !(on_line(poly[k]) && on_line(poly[k + 1])) && !seg_ok(orc.chk, pid, tr.layer, poly[k], poly[k + 1], net)) {
            fs += 1;
            continue;
        }
        if dbg {
            eprintln!("DEBUG detour net {} track {} pitch {} est {:.0} added {:.0} need {:.0} max {:.0} pieces {}", net, t, p, est, added, need, need_max, poly.len() - 1);
        }
        drop(orc);
        let info = format!("detour W {:?} pitch {} mode {}", lat.node_pos(wn), p, mode);
        return commit_poly(chk, w, net, t, &tr, poly, added, 1, need, info);
        }
    }
    if dbg {
        eprintln!("DEBUG detour net {} track {}: none (leg 1 failed {}, leg 2 failed {}, shape {})", net, t, f1, f2, fs);
    }
    none
}

// ------------------------------------------------------------------------------------------------ tuning

#[derive(Clone, Debug, Default)]
pub struct NetTune {
    pub net: NetId,
    pub before: f64,
    pub after: f64,
    pub bumps: usize,
    pub segments: usize,
    pub status: String,
    /// (fam, k, total before, target, hard minimum, total after)
    pub q: Vec<(char, usize, f64, f64, f64, f64)>,
}

#[derive(Clone, Debug, Default)]
pub struct TuneReport {
    pub nets: Vec<NetTune>,
    pub seconds: f64,
    /// insertions undone by the final audit (full checker)
    pub audit_rollbacks: usize,
}

/// Final audit (see `tune`): returns the nets whose insertions were undone.
fn audit_fix(chk: &mut Checker, w: &mut Work, active: &mut Vec<bool>) -> Vec<NetId> {
    let mut nets = Vec::new();
    for _round in 0..200 {
        sync_active(w, active);
        // owner entry of every live track made by an insertion
        let mut owner: HashMap<usize, usize> = HashMap::new();
        if let Some(log) = w.seclog.as_ref() {
            for (e, (_n, _rem, add, _)) in log.iter().enumerate() {
                if active[e] {
                    for &t in add {
                        owner.insert(t, e);
                    }
                }
            }
        }
        let cur_ix: Vec<usize> = (0..w.cur.len()).filter(|&i| w.cur[i].alive).collect();
        let routes = w.to_routes("audit");
        let mut c2 = Checker::new(chk.board.clone());
        let viol = c2.check_routes(&routes);
        // a violation counts when one side is meander copper off its base line (a base piece keeps the human
        // copper's own conflicts, which the input routes have too)
        let mut newest: Option<usize> = None;
        for v in &viol {
            for lab in [&v.a, &v.b] {
                let Some(i) = lab.strip_prefix('T').and_then(|s| s.parse::<usize>().ok()) else { continue };
                let Some(&ci) = cur_ix.get(i) else { continue };
                if w.base_pieces.contains(&ci) {
                    continue;
                }
                if let Some(&e) = owner.get(&ci) {
                    newest = Some(newest.map_or(e, |x: usize| x.max(e)));
                }
            }
        }
        let Some(e) = newest else { break };
        let n = w.seclog.as_ref().unwrap()[e].0;
        if debug_on() {
            eprintln!("DEBUG audit: undo insertion {} of net {} ({} violations)", e, n, viol.len());
            for v in &viol {
                let mine = [&v.a, &v.b].iter().any(|lab| lab.strip_prefix('T').and_then(|s| s.parse::<usize>().ok()).and_then(|i| cur_ix.get(i)).is_some_and(|ci| owner.get(ci) == Some(&e)));
                if mine {
                    let desc = |lab: &str| lab.strip_prefix('T').and_then(|s| s.parse::<usize>().ok()).and_then(|i| cur_ix.get(i)).map_or(lab.to_string(), |&ci| format!("{} net {} flags {} {:?}-{:?}", lab, w.cur[ci].t.net, w.cur[ci].t.flags, w.cur[ci].t.a, w.cur[ci].t.b));
                    eprintln!("   {} {} | {} L{}", v.rel, desc(&v.a), desc(&v.b), v.layer);
                }
            }
        }
        undo_entries(chk, w, active, |_| true, e, e + 1);
        if !nets.contains(&n) {
            nets.push(n);
        }
    }
    nets
}

/// A quantity of one net: a (fam, k) total over a track set, with its target, hard minimum and upper limit.
#[derive(Clone)]
struct Quant {
    fam: char,
    k: usize,
    total: f64,
    target: f64,
    hard: f64,
    upper: f64,
    set: Option<HashSet<usize>>,
}

/// The tuner's quantities per member net on `routes`: totals, A13 (or A4) targets, hard minimums and ceilings.
fn build_quants(board: &mut Board, routes: &Routes, g: &Groups, par: &Params) -> HashMap<NetId, Vec<Quant>> {
    let q0 = evaluate(board, routes, g);
    // targets per skew rule (A4) with the window floors folded in
    let rule_of = |fam: char, k: usize| g.rules.iter().find(|r| r.fam == fam && r.k == k);
    let mut quants: HashMap<NetId, Vec<Quant>> = HashMap::new();
    let ft_margin = |fam: char, k: usize| -> f64 {
        if g.rules.iter().any(|r| r.fam == fam && r.k == k && r.from_to.is_some()) {
            par.fromto_margin as f64
        } else {
            0.0
        }
    };
    let mut skeys: Vec<usize> = q0.iter().filter(|x| x.fam == 'S').map(|x| x.k).collect();
    skeys.sort_unstable();
    skeys.dedup();
    // windows first: per net the floor and ceiling of each L quantity
    for x in q0.iter().filter(|x| x.fam == 'L') {
        let m = par.win_margin as f64 + ft_margin('L', x.k);
        // A13 (default): the window's lower edge + min(0.5 width, cap) (an open window: + cap); plain A4: the lower
        // edge + the window margin
        let lo = match (x.min, par.skew_cap) {
            (None, _) => f64::MIN,
            (Some(v), None) => v as f64 + m,
            (Some(v), Some(c)) => {
                let half = x.max.map_or(c as f64, |hi| (0.5 * (hi - v) as f64).min(c as f64));
                v as f64 + half.max(m)
            }
        };
        let hi = x.max.map_or(f64::MAX, |v| v as f64 - m);
        quants.entry(x.net).or_default().push(Quant { fam: 'L', k: x.k, total: x.total, target: x.total.max(lo), hard: x.min.map_or(f64::MIN, |v| v as f64 + 1000.0), upper: hi, set: None });
    }
    for &k in &skeys {
        let mem: Vec<&QVal> = q0.iter().filter(|x| x.fam == 'S' && x.k == k).collect();
        let tol = rule_of('S', k).and_then(|r| r.max).unwrap_or(0) as f64;
        let mut tmax = mem.iter().map(|x| x.total).fold(f64::MIN, f64::max);
        // a window floor above the group maximum raises everyone (same item set assumed: 2-pin nets, hop 1)
        for x in &mem {
            if let Some(qs) = quants.get(&x.net) {
                for q in qs.iter().filter(|q| q.fam == 'L') {
                    if q.target > x.total && same_items(g, 'S', k, 'L', q.k) {
                        tmax = tmax.max(x.total + (q.target - q.total));
                    }
                }
            }
        }
        // item 11 step 4 (groups_first.py --open-policy complete; ITEM11_B.md B2): a group with open members takes its
        // TFLOOR (the largest committed length of an open member) into its maximum; no TFLOOR line, nothing changes
        if !g.tfloor.is_empty() {
            for (ix, grp) in g.groups.iter().enumerate() {
                if let Some(&f) = g.gi.get(ix).and_then(|gi| g.tfloor.get(gi)) {
                    if mem.iter().any(|x| grp.nets.contains(&x.net)) {
                        tmax = tmax.max(f as f64);
                    }
                }
            }
        }
        let m = ft_margin('S', k);
        // A13 (default): L_min,hard + min(0.5 tol, cap), L_min,hard = T - tol; plain A4 (PCBR_TUNE_A4=1): T - 0.5 tol.
        // A4 over-tunes wide tolerances (H13 CA, tol 27 mm: 256 mm added against the human's 234)
        let aim = match par.skew_cap {
            Some(c) => tmax - tol + (0.5 * tol).min(c as f64),
            None => tmax - 0.5 * tol,
        };
        for x in &mem {
            let hard = tmax - tol + 20_000.0 + m;
            let soft = aim.max(hard).min(tmax).max(x.total);
            quants.entry(x.net).or_default().push(Quant { fam: 'S', k, total: x.total, target: soft, hard, upper: tmax, set: None });
        }
    }
    quants
}

pub fn tune(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, time_limit_s: f64) -> TuneReport {
    let t0 = std::time::Instant::now();
    let pairs: HashSet<NetId> = chk.board.diff_pairs.iter().flat_map(|&(p, n)| [p, n]).collect();
    let routes = w.to_routes("eval");
    let q0 = evaluate(&mut chk.board, &routes, g);
    let mut quants = build_quants(&mut chk.board, &routes, g, par);
    // diff pairs first (coupled bumps), with first pick of the room as the human tunes them
    let pair_status = if pairs_on() { tune_pairs(chk, w, g, &mut quants, None) } else { HashMap::new() };
    let mut rep = TuneReport::default();
    // per net: (report index, quantities before tuning, quantities now)
    let mut state: Vec<(usize, Vec<Quant>, Vec<Quant>)> = Vec::new();
    // largest need first: neighbours share the free space, and the net that needs most should get it
    let need_of = |qs: &Vec<Quant>| qs.iter().map(|q| q.target - q.total).fold(0.0, f64::max);
    let mut nets: Vec<NetId> = quants.keys().copied().collect();
    nets.sort_by(|a, b| need_of(&quants[b]).partial_cmp(&need_of(&quants[a])).unwrap().then(a.cmp(b)));
    let dl0 = length::drc_net_lengths(&chk.board, &routes);
    // every meander insertion is logged (rip-up and retry undoes and redoes them)
    w.seclog = Some(Vec::new());
    let mut active: Vec<bool> = Vec::new();
    let relaxed = Params { relaxed: true, ..par.clone() };
    let wide = Params { relaxed: true, amp_relaxed: 6_000_000, ..par.clone() };
    let over = |t0: &std::time::Instant| time_limit_s > 0.0 && t0.elapsed().as_secs_f64() > time_limit_s;
    let release_first = std::env::var("PCBR_RES_RELEASE").map_or(true, |v| v != "target");
    for net in nets {
        let mut nt = NetTune { net, before: dl0.get(net as usize).copied().unwrap_or(0.0), ..Default::default() };
        let mut qs = quants.remove(&net).unwrap();
        // item sets: fromTo rules -> path tracks, else every track of the net
        for q in qs.iter_mut() {
            if let Some(r) = g.rules.iter().find(|r| r.fam == q.fam && r.k == q.k && r.nets.binary_search(&net).is_ok() && r.from_to.is_some()) {
                q.set = fromto_tracks(&chk.board, w, net, r.from_to.as_ref().unwrap());
                if q.set.is_none() {
                    nt.status = format!("no_path:{}{}", q.fam, q.k);
                }
            }
        }
        let init = qs.clone();
        let need_any = qs.iter().any(|q| q.target - q.total > 1000.0);
        if let Some(s) = pair_status.get(&net) {
            nt.status = s.clone();
        } else if !need_any {
            nt.status = if nt.status.is_empty() { "ok_untouched".into() } else { nt.status };
        } else if pairs.contains(&net) {
            nt.status = "pair_needs_tuning".into();
        } else if over(&t0) {
            nt.status = "time".into();
        } else {
            let np = g.netp.get(&net).cloned().unwrap_or_default();
            tune_net(chk, w, net, &mut qs, &np, par, &mut nt);
        }
        // a net releases its reservations after its first try: they kept the nets tuned before it out of its room;
        // held longer (PCBR_RES_RELEASE=target: until the net is at its targets) a band of a net that cannot reach its
        // target blocks its neighbours' later passes (dev: H15 CA0_A 3.0 mm short, H21 9 nets short instead of 5)
        if release_first || !qs.iter().any(|q| q.target - q.total > 1000.0) {
            release_bands(net);
        }
        state.push((rep.nets.len(), init, qs));
        rep.nets.push(nt);
    }
    // second pass for the nets left short: tighter pitch, taller bumps, shorter segments
    for si in 0..state.len() {
        let ri = state[si].0;
        if !(rep.nets[ri].status == "no_room" || rep.nets[ri].status == "short_soft") || over(&t0) {
            continue;
        }
        let net = rep.nets[ri].net;
        let np = g.netp.get(&net).cloned().unwrap_or_default();
        let nt = &mut rep.nets[ri];
        let st0 = nt.status.clone();
        nt.status.clear();
        tune_net(chk, w, net, &mut state[si].2, &np, &relaxed, nt);
        nt.status = format!("{}+relaxed:{}", st0, nt.status);
        if !state[si].2.iter().any(|q| q.target - q.total > 1000.0) {
            release_bands(net);
        }
    }
    // third pass for the nets still under their hard minimum: their meanders are undone and the net is tuned again
    // with bumps as tall as the free space allows (up to 6 mm); kept if the deficit shrinks
    let below0 = |qs: &[Quant]| qs.iter().any(|q| q.total < q.hard - 1.0);
    let deficit = |qs: &[Quant]| qs.iter().map(|q| (q.hard - q.total).max(0.0)).sum::<f64>();
    for si in 0..state.len() {
        let ri = state[si].0;
        if !below0(&state[si].2) || pairs.contains(&rep.nets[ri].net) || over(&t0) {
            continue;
        }
        let net = rep.nets[ri].net;
        let np = g.netp.get(&net).cloned().unwrap_or_default();
        let l0 = sync_active(w, &mut active);
        let mut set = vec![net];
        let undone = safe_undo(chk, w, &mut active, &mut set, l0);
        if set.is_empty() {
            continue;
        }
        let mut qs = state[si].1.clone();
        let mut nt = NetTune { net, ..Default::default() };
        tune_net(chk, w, net, &mut qs, &np, &wide, &mut nt);
        let l1 = sync_active(w, &mut active);
        if deficit(&qs) < deficit(&state[si].2) - 1.0 {
            let r = &mut rep.nets[ri];
            r.status = format!("{}+wide:{}", r.status, nt.status);
            r.bumps = nt.bumps;
            r.segments = nt.segments;
            state[si].2 = qs;
        } else {
            undo_entries(chk, w, &mut active, |_| true, l0, l1);
            redo_entries(chk, w, &mut active, &undone);
        }
    }
    // rip-up and retry: a net still under its hard minimum takes the space first; the neighbours whose meanders sit
    // within 3 mm of it are undone and tuned again after it; kept only when fewer nets end under their hard minimum
    let below = |qs: &[Quant]| qs.iter().any(|q| q.total < q.hard - 1.0);
    for _round in 0..2 {
        let mut shorts: Vec<usize> = (0..state.len()).filter(|&si| below(&state[si].2) && !pairs.contains(&rep.nets[state[si].0].net)).collect();
        if shorts.is_empty() || over(&t0) {
            break;
        }
        shorts.sort_by(|&a, &b| {
            let d = |si: usize| state[si].2.iter().map(|q| q.hard - q.total).fold(0.0, f64::max);
            d(b).partial_cmp(&d(a)).unwrap()
        });
        for si in shorts {
            if over(&t0) || !below(&state[si].2) {
                continue;
            }
            let s_net = rep.nets[state[si].0].net;
            // the short net's copper, per layer, grown by 3 mm
            let mut boxes: HashMap<LayerId, BBox> = HashMap::new();
            for t in w.tracks_of(s_net) {
                let tr = &w.cur[t].t;
                let bb = BBox::of_seg(tr.a, tr.b).inflate(3_000_000);
                boxes.entry(tr.layer).and_modify(|b| *b = b.union(&bb)).or_insert(bb);
            }
            sync_active(w, &mut active);
            let log = w.seclog.as_ref().unwrap();
            let mut nb: Vec<NetId> = Vec::new();
            for (e, (n, _rem, add, _)) in log.iter().enumerate() {
                if !active[e] || *n == s_net || nb.contains(n) {
                    continue;
                }
                if add.iter().any(|&t| {
                    let tr = &w.cur[t].t;
                    boxes.get(&tr.layer).is_some_and(|b| b.overlaps(&BBox::of_seg(tr.a, tr.b)))
                }) {
                    nb.push(*n);
                }
            }
            if nb.is_empty() {
                continue;
            }
            let l0 = sync_active(w, &mut active);
            // undo the meanders of the short net and of its neighbours (newest first), except those of a net whose
            // base would come back into tuned copper
            let mut set = nb.clone();
            set.push(s_net);
            let undone = safe_undo(chk, w, &mut active, &mut set, l0);
            if !set.contains(&s_net) {
                redo_entries(chk, w, &mut active, &undone);
                continue;
            }
            nb.retain(|n| set.contains(n));
            let mut idx: Vec<usize> = nb.iter().filter_map(|n| state.iter().position(|s| rep.nets[s.0].net == *n)).collect();
            // the neighbours with the largest need go first after the short net
            idx.sort_by(|&a, &b| need_of(&state[b].1).partial_cmp(&need_of(&state[a].1)).unwrap().then(a.cmp(&b)));
            let bad_before = 1 + idx.iter().filter(|&&i| below(&state[i].2)).count();
            let def_before = deficit(&state[si].2) + idx.iter().map(|&i| deficit(&state[i].2)).sum::<f64>();
            // the short net first (tall bumps allowed), then the neighbours from their untuned state
            let mut trial: Vec<(usize, Vec<Quant>, NetTune)> = Vec::new();
            let mut order = vec![si];
            order.extend(idx.iter().copied());
            for &i in &order {
                let ri = state[i].0;
                let net = rep.nets[ri].net;
                let np = g.netp.get(&net).cloned().unwrap_or_default();
                let mut qs = state[i].1.clone();
                let mut nt = NetTune { net, ..Default::default() };
                if !qs.iter().any(|q| q.target - q.total > 1000.0) {
                    nt.status = "ok_untouched".into();
                } else if i == si {
                    tune_net(chk, w, net, &mut qs, &np, &wide, &mut nt);
                    nt.status = format!("wide:{}", nt.status);
                } else {
                    let e0 = sync_active(w, &mut active);
                    tune_net(chk, w, net, &mut qs, &np, par, &mut nt);
                    if nt.status == "no_room" || nt.status == "short_soft" {
                        let st0 = nt.status.clone();
                        nt.status.clear();
                        tune_net(chk, w, net, &mut qs, &np, &relaxed, &mut nt);
                        nt.status = format!("{}+relaxed:{}", st0, nt.status);
                    }
                    // a neighbour left under its minimum: its trial meanders out, tall bumps from its untuned state;
                    // the result with the smaller deficit stays
                    if below(&qs) {
                        let e1 = sync_active(w, &mut active);
                        let undone_n = undo_entries(chk, w, &mut active, |n| n == net, e0, e1);
                        let mut qs2 = state[i].1.clone();
                        let mut nt2 = NetTune { net, ..Default::default() };
                        tune_net(chk, w, net, &mut qs2, &np, &wide, &mut nt2);
                        let e2 = sync_active(w, &mut active);
                        if deficit(&qs2) < deficit(&qs) - 1.0 {
                            nt = nt2;
                            nt.status = format!("wide:{}", nt.status);
                            qs = qs2;
                        } else {
                            undo_entries(chk, w, &mut active, |_| true, e1, e2);
                            redo_entries(chk, w, &mut active, &undone_n);
                        }
                    }
                }
                trial.push((i, qs, nt));
            }
            let bad_after = trial.iter().filter(|(_, qs, _)| below(qs)).count();
            let def_after: f64 = trial.iter().map(|(_, qs, _)| deficit(qs)).sum();
            if debug_on() {
                let s: Vec<String> = trial.iter().map(|(i, qs, nt)| {
                    let d = qs.iter().map(|q| q.hard - q.total).fold(f64::MIN, f64::max);
                    format!("{}:{}:{:.2}", rep.nets[state[*i].0].net, nt.status, d / 1e6)
                }).collect();
                eprintln!("DEBUG ripup net {} neighbours {:?} bad {} -> {} [{}]", s_net, nb, bad_before, bad_after, s.join(" "));
            }
            let log_len = sync_active(w, &mut active);
            if bad_after < bad_before || (bad_after == bad_before && def_after < def_before - 1000.0) {
                for (i, qs, nt) in trial {
                    let ri = state[i].0;
                    let r = &mut rep.nets[ri];
                    r.status = format!("ripup:{}", nt.status);
                    r.bumps = nt.bumps;
                    r.segments = nt.segments;
                    state[i].2 = qs;
                }
            } else {
                // roll back: the trial's insertions out, the undone ones back in
                undo_entries(chk, w, &mut active, |_| true, l0, log_len);
                redo_entries(chk, w, &mut active, &undone);
            }
        }
    }
    // deep pass for the nets still under their hard minimum: stubs and meander copper are grown too (nested bumps),
    // periods start a chamfer from the base ends, bumps up to 6 mm
    let deep = Params { relaxed: true, deep: true, amp_relaxed: 6_000_000, ..par.clone() };
    for si in 0..state.len() {
        let ri = state[si].0;
        if !below(&state[si].2) || pairs.contains(&rep.nets[ri].net) || over(&t0) {
            continue;
        }
        let net = rep.nets[ri].net;
        let np = g.netp.get(&net).cloned().unwrap_or_default();
        let d0 = deficit(&state[si].2);
        let mut nt = NetTune { net, ..Default::default() };
        tune_net(chk, w, net, &mut state[si].2, &np, &deep, &mut nt);
        let r = &mut rep.nets[ri];
        if debug_on() {
            eprintln!("DEBUG deep net {} deficit {:.0} -> {:.0} ({})", net, d0, deficit(&state[si].2), nt.status);
        }
        r.status = format!("{}+deep:{}", r.status, nt.status);
        r.bumps += nt.bumps;
        r.segments += nt.segments;
    }
    // detour pass (ARCH R6) for the nets still under their hard minimum. The free room a detour needs is usually
    // taken by the bumps of nets tuned earlier (H20: DQ12 and A8 in DQ10's loops), so this is a rip-up too: the
    // short net's meanders and those of every net with meander copper within 6 mm of it are undone; the short net
    // goes first (detours on its longest tracks, then accordions as before), then the neighbours from their untuned
    // state; kept when fewer nets end under their hard minimum, or as many with a smaller total deficit
    let detour = Params { detour: true, ..par.clone() };
    for si in 0..state.len() {
        let ri = state[si].0;
        if !par.detour_pass || !below(&state[si].2) || pairs.contains(&rep.nets[ri].net) || over(&t0) {
            continue;
        }
        let s_net = rep.nets[ri].net;
        let mut boxes: HashMap<LayerId, BBox> = HashMap::new();
        for t in w.tracks_of(s_net) {
            let tr = &w.cur[t].t;
            let bb = BBox::of_seg(tr.a, tr.b).inflate(6_000_000);
            boxes.entry(tr.layer).and_modify(|b| *b = b.union(&bb)).or_insert(bb);
        }
        sync_active(w, &mut active);
        let mut nb: Vec<NetId> = Vec::new();
        {
            let log = w.seclog.as_ref().unwrap();
            for (e, (n, _rem, add, _)) in log.iter().enumerate() {
                if !active[e] || *n == s_net || nb.contains(n) || pairs.contains(n) {
                    continue;
                }
                if add.iter().any(|&t| {
                    let tr = &w.cur[t].t;
                    boxes.get(&tr.layer).is_some_and(|b| b.overlaps(&BBox::of_seg(tr.a, tr.b)))
                }) {
                    nb.push(*n);
                }
            }
        }
        let l0 = sync_active(w, &mut active);
        let mut set = nb.clone();
        set.push(s_net);
        let undone = safe_undo(chk, w, &mut active, &mut set, l0);
        if !set.contains(&s_net) {
            redo_entries(chk, w, &mut active, &undone);
            continue;
        }
        nb.retain(|n| set.contains(n));
        let mut idx: Vec<usize> = nb.iter().filter_map(|n| state.iter().position(|s| rep.nets[s.0].net == *n)).collect();
        idx.sort_by(|&a, &b| need_of(&state[b].1).partial_cmp(&need_of(&state[a].1)).unwrap().then(a.cmp(&b)));
        let bad_before = 1 + idx.iter().filter(|&&i| below(&state[i].2)).count();
        let def_before = deficit(&state[si].2) + idx.iter().map(|&i| deficit(&state[i].2)).sum::<f64>();
        let mut trial: Vec<(usize, Vec<Quant>, NetTune)> = Vec::new();
        let mut order = vec![si];
        order.extend(idx.iter().copied());
        for &i in &order {
            let net = rep.nets[state[i].0].net;
            let np = g.netp.get(&net).cloned().unwrap_or_default();
            let mut qs = state[i].1.clone();
            let mut nt = NetTune { net, ..Default::default() };
            let seq: Vec<&Params> = if i == si { vec![&detour, par, &relaxed, &wide, &deep] } else { vec![par, &relaxed, &wide] };
            let mut st = String::new();
            for (pi, p) in seq.iter().enumerate() {
                if !qs.iter().any(|q| q.target - q.total > 1000.0) || over(&t0) {
                    break;
                }
                // a neighbour gets tall bumps only when it is still under its hard minimum
                if i != si && pi == 2 && !below(&qs) {
                    break;
                }
                let mut n2 = NetTune { net, ..Default::default() };
                tune_net(chk, w, net, &mut qs, &np, p, &mut n2);
                st = if st.is_empty() { n2.status.clone() } else { format!("{}+{}", st, n2.status) };
                nt.bumps += n2.bumps;
                nt.segments += n2.segments;
            }
            nt.status = if i == si { format!("detour:{}", if st.is_empty() { "ok_untouched".into() } else { st }) } else if st.is_empty() { "ok_untouched".into() } else { st };
            trial.push((i, qs, nt));
        }
        let bad_after = trial.iter().filter(|(_, qs, _)| below(qs)).count();
        let def_after: f64 = trial.iter().map(|(_, qs, _)| deficit(qs)).sum();
        if debug_on() {
            eprintln!("DEBUG detour net {} neighbours {:?} bad {} -> {} deficit {:.0} -> {:.0} ({})", s_net, nb, bad_before, bad_after, def_before, def_after, trial[0].2.status);
        }
        let l1 = sync_active(w, &mut active);
        if bad_after < bad_before || (bad_after == bad_before && def_after < def_before - 1000.0) {
            for (i, qs, nt) in trial {
                let r = &mut rep.nets[state[i].0];
                r.status = format!("{}+R6:{}", r.status, nt.status);
                r.bumps = nt.bumps;
                r.segments = nt.segments;
                state[i].2 = qs;
            }
        } else {
            undo_entries(chk, w, &mut active, |_| true, l0, l1);
            redo_entries(chk, w, &mut active, &undone);
        }
    }
    // final audit with the full checker (as `pcbr check`): a roll-back revives a base track without a test, and
    // another net's bump may have reached into the base line under one of this net's bumps meanwhile (H01 A4 / A0).
    // The newest insertion that made a violating track is undone until no violation involves tuned copper.
    // The nets rolled back are read again and tuned again (every insertion is tested, base pieces included).
    for _round in 0..3 {
        let rolled = audit_fix(chk, w, &mut active);
        if rolled.is_empty() {
            break;
        }
        rep.audit_rollbacks += rolled.len();
        let routes = w.to_routes("eval");
        let qa = evaluate(&mut chk.board, &routes, g);
        for si in 0..state.len() {
            let ri = state[si].0;
            let net = rep.nets[ri].net;
            if !rolled.contains(&net) {
                continue;
            }
            for q in state[si].2.iter_mut() {
                if let Some(x) = qa.iter().find(|x| x.fam == q.fam && x.k == q.k && x.net == net) {
                    q.total = x.total;
                }
            }
            let np = g.netp.get(&net).cloned().unwrap_or_default();
            let mut st = String::from("audit_rollback");
            for p in [par, &relaxed, &wide, &deep] {
                if !state[si].2.iter().any(|q| q.target - q.total > 1000.0) || over(&t0) {
                    break;
                }
                let mut nt = NetTune { net, ..Default::default() };
                tune_net(chk, w, net, &mut state[si].2, &np, p, &mut nt);
                st = format!("{}+{}", st, nt.status);
                rep.nets[ri].bumps += nt.bumps;
                rep.nets[ri].segments += nt.segments;
            }
            rep.nets[ri].status = format!("{}+{}", rep.nets[ri].status, st);
        }
    }
    w.seclog = None;
    for (ri, _init, qs) in &state {
        for q in qs {
            rep.nets[*ri].q.push((q.fam, q.k, f64::NAN, q.target, q.hard, q.total));
        }
    }
    // final exact lengths
    let routes = w.to_routes("eval");
    let q1 = evaluate(&mut chk.board, &routes, g);
    let dl1 = length::drc_net_lengths(&chk.board, &routes);
    for nt in rep.nets.iter_mut() {
        nt.after = dl1.get(nt.net as usize).copied().unwrap_or(0.0);
        for e in nt.q.iter_mut() {
            e.2 = q0.iter().find(|x| x.fam == e.0 && x.k == e.1 && x.net == nt.net).map_or(f64::NAN, |x| x.total);
            e.5 = q1.iter().find(|x| x.fam == e.0 && x.k == e.1 && x.net == nt.net).map_or(f64::NAN, |x| x.total);
        }
    }
    rep.seconds = t0.elapsed().as_secs_f64();
    rep
}

/// Extends the active flags to the log's length (new entries are active); returns the log length.
fn sync_active(w: &Work, active: &mut Vec<bool>) -> usize {
    let n = w.seclog.as_ref().map_or(0, |l| l.len());
    while active.len() < n {
        active.push(true);
    }
    n
}

/// Undoes the active logged insertions lo..hi of the nets `pred` accepts, newest first; returns their indices.
fn undo_entries(chk: &mut Checker, w: &mut Work, active: &mut [bool], pred: impl Fn(NetId) -> bool, lo: usize, hi: usize) -> Vec<usize> {
    let mut out = Vec::new();
    for e in (lo..hi).rev() {
        let (n, rem, add, _) = w.seclog.as_ref().unwrap()[e].clone();
        if !active[e] || !pred(n) {
            continue;
        }
        for &t in &add {
            w.remove_track(chk, t);
        }
        for &t in &rem {
            w.revive(chk, t);
        }
        active[e] = false;
        out.push(e);
    }
    out
}

/// A rip-up's undo: the active insertions 0..hi of the nets in `set` (newest first), kept only when every base track
/// that comes back is clear of the tuned copper still in place (another net's insertion may have taken the base line's
/// room since: H22, a rip-up of A12 revived A12's base track into a bump of A4, and the final audit then rolled A4
/// back). A net whose base would collide keeps its meanders and leaves `set`, and the undo is tried again without it.
/// Returns the undone entries (none when `set` ends empty).
fn safe_undo(chk: &mut Checker, w: &mut Work, active: &mut [bool], set: &mut Vec<NetId>, hi: usize) -> Vec<usize> {
    loop {
        if set.is_empty() {
            return Vec::new();
        }
        let undone = {
            let s = set.clone();
            undo_entries(chk, w, active, |n| s.contains(&n), 0, hi)
        };
        // tuned copper still in place: the live tracks of the active insertions
        let mut owned: HashSet<ItemId> = HashSet::new();
        if let Some(log) = w.seclog.as_ref() {
            for (e, (_n, _rem, add, _)) in log.iter().enumerate() {
                if e < active.len() && active[e] {
                    owned.extend(add.iter().filter(|&&t| w.cur[t].alive).map(|&t| w.cur[t].id));
                }
            }
        }
        let mut bad: Vec<NetId> = Vec::new();
        for &e in &undone {
            let (n, rem, _, _) = w.seclog.as_ref().unwrap()[e].clone();
            if bad.contains(&n) {
                continue;
            }
            for t in rem {
                if !w.cur[t].alive {
                    continue;
                }
                let tr = w.cur[t].t.clone();
                let pid = w.synth_profile(chk, tr.net, tr.width);
                if chk.legal_segment(pid, tr.layer, tr.a, tr.b, tr.net).iter().any(|c| matches!(c, Conflict::Routed(id, _) if owned.contains(id))) {
                    if debug_on() {
                        eprintln!("DEBUG rip-up: net {} base T{} would collide with tuned copper; its meanders stay", n, t);
                    }
                    bad.push(n);
                    break;
                }
            }
        }
        if bad.is_empty() {
            return undone;
        }
        redo_entries(chk, w, active, &undone);
        set.retain(|n| !bad.contains(n));
    }
}

/// Redoes undone insertions (oldest first).
fn redo_entries(chk: &mut Checker, w: &mut Work, active: &mut [bool], undone: &[usize]) {
    for &e in undone.iter().rev() {
        let (_n, rem, add, _) = w.seclog.as_ref().unwrap()[e].clone();
        for &t in &rem {
            w.remove_track(chk, t);
        }
        for &t in &add {
            w.revive(chk, t);
        }
        active[e] = true;
    }
}

/// Do two rules count the same items of a net? (Both without fromTo, or the same from-to patterns.)
fn same_items(g: &Groups, fa: char, ka: usize, fb: char, kb: usize) -> bool {
    let ra = g.rules.iter().find(|r| r.fam == fa && r.k == ka).and_then(|r| r.from_to.clone());
    let rb = g.rules.iter().find(|r| r.fam == fb && r.k == kb).and_then(|r| r.from_to.clone());
    ra == rb || ra.is_none() || rb.is_none()
}

fn tune_net(chk: &mut Checker, w: &mut Work, net: NetId, qs: &mut [Quant], np: &NetP, par: &Params, nt: &mut NetTune) {
    loop {
        // the net's copper now (the deep pass grows meander copper made in this loop too)
        let all: HashSet<usize> = w.tracks_of(net).into_iter().collect();
        // most specific quantity still short of its target
        let mut order: Vec<usize> = (0..qs.len()).filter(|&i| qs[i].target - qs[i].total > 1000.0).collect();
        if order.is_empty() {
            break;
        }
        order.sort_by_key(|&i| qs[i].set.as_ref().map_or(usize::MAX, |s| s.len()));
        let qi = order[0];
        let need = qs[qi].target - qs[qi].total;
        // tracks whose growth would push another quantity over its ceiling are not eligible
        let mut elig: HashSet<usize> = qs[qi].set.clone().unwrap_or_else(|| all.clone());
        for (j, q) in qs.iter().enumerate() {
            if j != qi && q.upper - q.total < need {
                match &q.set {
                    Some(s) => elig.retain(|t| !s.contains(t)),
                    None => elig.clear(),
                }
            }
        }
        if qs[qi].upper - qs[qi].total < need {
            nt.status = "ceiling".into();
            break;
        }
        // short chamfers when every quantity of the net is a whole-net sum (no fromTo path)
        let fine = par.fine_chamfer && qs.iter().all(|q| q.set.is_none());
        // room under the ceilings of the quantities the eligible tracks hold (a detour may add more than the need)
        let room = qs.iter().map(|q| q.upper - q.total).filter(|&r| r >= need).fold(f64::MAX, f64::min);
        let (added, used) = grow(chk, w, net, &elig, need, room, np, par, fine, nt);
        if debug_net() == Some(net) {
            eprintln!("DEBUG tune_net {} q {}{} total {:.0} target {:.0} need {:.0} added {:.0} relaxed {} amp {} grown {:?}", net, qs[qi].fam, qs[qi].k, qs[qi].total, qs[qi].target, need, added, par.relaxed, par.amp_relaxed,
                used.iter().map(|(o, (n, a))| (*o, n.len(), *a as i64)).collect::<Vec<_>>());
        }
        if added <= 0.5 {
            nt.status = if qs[qi].total >= qs[qi].hard { "short_soft".into() } else { "no_room".into() };
            break;
        }
        // book the length on every quantity that holds the grown tracks; the new tracks join their sets
        for q in qs.iter_mut() {
            let holds = match &q.set {
                None => true,
                Some(s) => used.iter().any(|(old, _)| s.contains(old)),
            };
            if holds {
                q.total += used.iter().filter(|(old, _)| q.set.as_ref().map_or(true, |s| s.contains(old))).map(|(_, a)| a.1).sum::<f64>();
            }
            if let Some(s) = q.set.as_mut() {
                for (old, (newt, _)) in &used {
                    if s.remove(old) {
                        s.extend(newt.iter().copied());
                    }
                }
            }
        }
    }
    if nt.status.is_empty() {
        nt.status = "tuned".into();
    }
}

/// Adds up to `need` on the eligible tracks of `net`: longest straight segments first, as much per segment as fits.
/// Returns (added, [(old track, (new tracks, added on it))]).
#[allow(clippy::too_many_arguments)]
fn grow(chk: &mut Checker, w: &mut Work, net: NetId, elig: &HashSet<usize>, need: f64, room: f64, np: &NetP, par: &Params, fine: bool, nt: &mut NetTune) -> (f64, Vec<(usize, (Vec<usize>, f64))>) {
    let mut cand: Vec<usize> = elig.iter().copied().filter(|&t| {
        let c = &w.cur[t];
        // meander copper made here is not meandered again (except in the deep pass: nested bumps; detours take the
        // base pieces too). Fixed pre-routes (flag F: S1 escapes, frozen members) are never meandered: FORMAT §2,
        // only S5 pass 5 and the S6 repair loop may change them
        c.alive && c.arc.is_none() && is_octilinear(c.t.a, c.t.b) && !c.t.flags.contains('F') && (par.deep || !c.t.flags.contains('M') || (par.detour && w.base_pieces.contains(&t)))
    }).collect();
    cand.sort_by(|&a, &b| dist(w.cur[b].t.a, w.cur[b].t.b).partial_cmp(&dist(w.cur[a].t.a, w.cur[a].t.b)).unwrap().then(a.cmp(&b)));
    if par.detour {
        cand.truncate(8);
    }
    let mut rem = need;
    let mut used = Vec::new();
    let mut total = 0.0;
    for t in cand {
        if rem <= 0.5 {
            break;
        }
        if par.detour {
            let (added, nb, newt) = detour_track(chk, w, net, t, rem, room - total, par.own_gap_w, fine);
            if nb == 0 {
                continue;
            }
            nt.segments += 1;
            rem -= added;
            total += added;
            used.push((t, (newt, added)));
            continue;
        }
        let tr = w.cur[t].t.clone();
        let wd = tr.width;
        let clr = chk.board.track_rule(chk.board.nets[net as usize].cls, tr.layer, &Shape::Capsule { a: tr.a, b: tr.b, r: (wd + 1) / 2 }).map_or(wd, |r| r.clr);
        let (pitch, amp, min_len) = if par.deep {
            (2 * wd, par.amp_relaxed, 3.0 * wd as f64)
        } else if par.relaxed {
            (2 * wd, par.amp_relaxed, 2.0 * wd as f64 + 4.0 * wd as f64)
        } else {
            let pitch = if np.spacing > 0 { np.spacing.max(2 * wd) } else { (2 * clr).max(3 * wd) };
            let amp = if np.amp > 0 { np.amp.clamp(500_000, 2_000_000) } else { par.amp_default };
            (pitch, amp, 2.0 * pitch as f64 + 4.0 * wd as f64)
        };
        if dist(tr.a, tr.b) < min_len {
            continue;
        }
        let (added, bumps, newt) = meander_track(chk, w, net, t, rem, pitch, amp, par.own_gap_w, fine, par.deep);
        if bumps == 0 {
            continue;
        }
        nt.bumps += bumps;
        nt.segments += 1;
        rem -= added;
        total += added;
        used.push((t, (newt, added)));
    }
    (total, used)
}

// ------------------------------------------------------------------------------------------------ diff pairs (step 3)

/// Diff pairs untuned and tuned coupled (PCBR_TUNE_PAIRS=1; PCBR_TUNE_UNTUNE_PAIRS=1 untunes them only).
fn pairs_on() -> bool {
    std::env::var("PCBR_TUNE_PAIRS").is_ok_and(|v| v == "1")
}

/// KiCad's coupling of diff pair (p, n) in the current layout (`length::diff_pair`, the DRC's semantics):
/// (uncoupled, length of the coupled pieces whose gap is outside the layer's diff_pair_gap window).
fn pair_state(chk: &Checker, w: &Work, p: NetId, n: NetId, rules: &PairRules) -> (i64, i64) {
    let mut r = Routes::new(w.source, "pair");
    let mut ids = Vec::new();
    let mut ix = vec![usize::MAX; w.cur.len()];
    for (i, c) in w.cur.iter().enumerate() {
        if c.alive && (c.t.net == p || c.t.net == n) {
            ix[i] = r.tracks.len();
            r.tracks.push(c.t.clone());
            ids.push(c.id);
        }
    }
    for a in &w.arcs {
        if a.tracks.iter().all(|&t| ix[t] != usize::MAX) {
            let t0 = ix[a.tracks[0]];
            if a.tracks.iter().enumerate().all(|(j, &t)| ix[t] == t0 + j) {
                r.arcs.push((t0, a.tracks.len(), a.mid));
            }
        }
    }
    let eps = chk.board.rules.kicad_eps;
    let d = length::diff_pair(chk, &r, &ids, p, n, None, eps);
    let bad: i64 = d
        .coupled
        .iter()
        .filter(|c| {
            let (lo, _, hi) = rules.gap.get(c.layer as usize).copied().unwrap_or((None, None, None));
            lo.is_some_and(|m| c.gap < m - eps) || hi.is_some_and(|m| c.gap > m + eps)
        })
        .map(|c| c.len_n)
        .sum();
    (d.uncoupled, bad)
}

/// Is the pair's coupling after a change acceptable against before: no new out-of-window coupled length, and the
/// uncoupled length within the rule (or not above what it was).
fn pair_ok(before: (i64, i64), after: (i64, i64), rules: &PairRules) -> bool {
    after.1 <= before.1 + 1000 && rules.unc_max.map_or(true, |m| after.0 <= m.max(before.0))
}

/// The diff pairs among the group members: (p, n, rules).
fn member_pairs(b: &Board, g: &Groups) -> Vec<(NetId, NetId, PairRules)> {
    let mem: HashSet<NetId> = g.member_nets().into_iter().collect();
    b.diff_pairs.iter().filter(|(p, n)| mem.contains(p) || mem.contains(n)).map(|&(p, n)| (p, n, pair_rules(b, p))).collect()
}

/// Run-local frame of a straight octilinear segment: 0 horizontal, 1 vertical, 2 along ±(1,1), 3 along ±(1,−1).
fn frame_of(a: Pt, b: Pt) -> Option<u8> {
    if a == b {
        None
    } else if a.y == b.y {
        Some(0)
    } else if a.x == b.x {
        Some(1)
    } else if b.x - a.x == b.y - a.y {
        Some(2)
    } else if b.x - a.x == a.y - b.y {
        Some(3)
    } else {
        None
    }
}

/// World point -> (along, across) in frame k; the diagonal frames use (x ± y), unit 1/√2 nm (`fscale`).
fn floc(k: u8, q: Pt) -> (i64, i64) {
    match k {
        0 => (q.x, q.y),
        1 => (q.y, q.x),
        2 => (q.x + q.y, q.y - q.x),
        _ => (q.x - q.y, q.x + q.y),
    }
}

/// Inverse of `floc` (diagonal frames: x ≡ y (mod 2) for an integer point).
fn fwor(k: u8, x: i64, y: i64) -> Pt {
    match k {
        0 => Pt::new(x, y),
        1 => Pt::new(y, x),
        2 => Pt::new((x - y) / 2, (x + y) / 2),
        _ => Pt::new((x + y) / 2, (y - x) / 2),
    }
}

/// World length of one local unit of frame k.
fn fscale(k: u8) -> f64 {
    if k < 2 {
        1.0
    } else {
        SQRT_2 / 2.0
    }
}

/// One coupled bump in run-local coordinates (x along the run, y across): the two lines of the pair both bump to side
/// `sg` (±1); A is the line on that side (at `ya`), B the other (at ya − sg·d, d the centre distance). A's base piece
/// [x0, x1] becomes a U of height h with 45° chamfers c; B's is the same U nested inside at distance d (its 45° pieces
/// offset by t = ⌈d(√2 − 1)⌉ along the run, so their gap is ≥ the nominal one). Both lines gain 2h − 4c(2 − √2).
fn cbump(x0: i64, x1: i64, ya: i64, d: i64, sg: i64, h: i64, c: i64) -> ([(i64, i64); 8], [(i64, i64); 8]) {
    let t = ((d as f64) * (SQRT_2 - 1.0)).ceil() as i64;
    let yb = ya - sg * d;
    let a = [(x0, ya), (x0 + c, ya + sg * c), (x0 + c, ya + sg * (h - c)), (x0 + 2 * c, ya + sg * h), (x1 - 2 * c, ya + sg * h), (x1 - c, ya + sg * (h - c)), (x1 - c, ya + sg * c), (x1, ya)];
    let b = [
        (x0 + t, yb),
        (x0 + c + d, yb + sg * (d + c - t)),
        (x0 + c + d, yb + sg * (d + h - c - t)),
        (x0 + 2 * c + t, yb + sg * h),
        (x1 - 2 * c - t, yb + sg * h),
        (x1 - c - d, yb + sg * (d + h - c - t)),
        (x1 - c - d, yb + sg * (d + c - t)),
        (x1 - t, yb),
    ];
    (a, b)
}

/// Coupled length tuning of the member diff pairs (step 3). Per pair, the length both lines still need (the larger
/// need of P and N, capped by the ceilings of both) is added with coupled bumps (`cbump`) on the pair's straight
/// coupled axis-parallel runs, longest run first, each bump as tall as is free (up to 3 mm) and no taller than the
/// rest needs. The intra-pair skew is unchanged. A run is kept only when every new piece is legal (both nets, own-net
/// copper kept clear) and the pair's KiCad coupling passes `pair_ok` (one retry with fewer bumps when the uncoupled
/// length is over). `only`: just the pair with that P net. Returns per tuned net its status.
fn tune_pairs(chk: &mut Checker, w: &mut Work, g: &Groups, quants: &mut HashMap<NetId, Vec<Quant>>, only: Option<NetId>) -> HashMap<NetId, String> {
    let mut status: HashMap<NetId, String> = HashMap::new();
    const HMAX: i64 = 3_000_000;
    const HQ: i64 = 10_000;
    for (p, n, rules) in member_pairs(&chk.board, g) {
        if only.is_some_and(|o| o != p) {
            continue;
        }
        let (Some(qp), Some(qn)) = (quants.get(&p), quants.get(&n)) else { continue };
        let need = |qs: &Vec<Quant>| qs.iter().map(|q| q.target - q.total).fold(0.0, f64::max);
        let ceil = |qs: &Vec<Quant>| qs.iter().map(|q| q.upper - q.total).fold(f64::MAX, f64::min);
        let want = need(qp).max(need(qn)).min(ceil(qp).min(ceil(qn)));
        if want <= 1000.0 {
            continue;
        }
        // straight coupled runs (any octilinear heading): (overlap length, P track, N track)
        let mut runs: Vec<(f64, usize, usize)> = Vec::new();
        for tp in w.tracks_of(p) {
            let a = &w.cur[tp];
            let Some(k) = frame_of(a.t.a, a.t.b).filter(|_| a.arc.is_none()) else { continue };
            for tn in w.tracks_of(n) {
                let b = &w.cur[tn];
                if b.arc.is_some() || b.t.layer != a.t.layer || frame_of(b.t.a, b.t.b) != Some(k) {
                    continue;
                }
                let (pa, pb, na, nb) = (floc(k, a.t.a), floc(k, a.t.b), floc(k, b.t.a), floc(k, b.t.b));
                let ov = pa.0.min(pb.0).max(na.0.min(nb.0)) - (pa.0.max(pb.0).min(na.0.max(nb.0)));
                let gap = ((pa.1 - na.1).abs() as f64 * fscale(k)).round() as i64 - (a.t.width + b.t.width) / 2;
                let (lo, _, hi) = rules.gap.get(a.t.layer as usize).copied().unwrap_or((None, None, None));
                if ov < 0 && !lo.is_some_and(|m| gap < m - 1000) && !hi.is_some_and(|m| gap > m + 1000) && gap > 0 {
                    runs.push((-ov as f64 * fscale(k), tp, tn));
                }
            }
        }
        runs.sort_by(|x, y| y.0.partial_cmp(&x.0).unwrap().then(x.1.cmp(&y.1)));
        let mut rem = want;
        let mut added_total = 0.0;
        let mut nb_total = 0usize;
        let mut st0 = pair_state(chk, w, p, n, &rules);
        for &(_, tp, tn) in &runs {
            if rem <= 1000.0 {
                break;
            }
            if !w.cur[tp].alive || !w.cur[tn].alive {
                continue;
            }
            let (ta, tb) = (w.cur[tp].t.clone(), w.cur[tn].t.clone());
            let layer = ta.layer;
            // run-local frame; on a diagonal run the local unit is 1/√2 nm and every local x ≡ y (mod 2) (integer
            // world points): even offsets, t ≡ d (mod 2), x0 ≡ ya (mod 2)
            let k = frame_of(ta.a, ta.b).unwrap();
            let sc = fscale(k);
            let dg = k >= 2;
            let loc = |q: Pt| floc(k, q);
            let wor = |x: i64, y: i64| fwor(k, x, y);
            let up = |v: i64, q: i64| (v + q - 1) / q * q;
            let (yp, yn) = (loc(ta.a).1, loc(tb.a).1);
            let d = (yp - yn).abs();
            let wd = ta.width.max(tb.width);
            let wl = (wd as f64 / sc).ceil() as i64;
            let hq = if dg { up((HQ as f64 / sc) as i64, 2) } else { HQ };
            let c = if dg { up(d.max(wl), 10) } else { up(d.max(wd), 5_000) };
            let mut t = ((d as f64) * (SQRT_2 - 1.0)).ceil() as i64;
            if dg && (t - d) % 2 != 0 {
                t += 1;
            }
            let top = up((2 * wl).max(d), 2);
            let span = 4 * c + 2 * t + top;
            let space = up((2 * wl).max(d), 2);
            let m = c + d + wl;
            let ov0 = loc(ta.a).0.min(loc(ta.b).0).max(loc(tb.a).0.min(loc(tb.b).0)) + m;
            let ov1 = loc(ta.a).0.max(loc(ta.b).0).min(loc(tb.a).0.max(loc(tb.b).0)) - m;
            let hmin = up(2 * c + d + wl, hq);
            let hmax = (HMAX as f64 / sc) as i64 / hq * hq;
            let gain = |h: i64| sc * (2.0 * h as f64 - 4.0 * c as f64 * (2.0 - SQRT_2));
            let (pid_p, pid_n) = (w.synth_profile(chk, p, ta.width), w.synth_profile(chk, n, tb.width));
            let (own_p, own_n) = (own_shapes(&chk.board, w, p, layer), own_shapes(&chk.board, w, n, layer));
            w.lift(chk, tp);
            w.lift(chk, tn);
            // the bumps per side: (x0, h)
            let mut best: (f64, i64, Vec<(i64, i64)>) = (0.0, 1, Vec::new());
            for sg in [1i64, -1] {
                // A: the line on the bump side
                let p_is_a = (yp - yn) * sg > 0;
                let ya = if p_is_a { yp } else { yn };
                let (na_, nb_) = if p_is_a { (p, n) } else { (n, p) };
                let (pa_, pb_) = if p_is_a { (pid_p, pid_n) } else { (pid_n, pid_p) };
                let (oa, ob) = if p_is_a { (&own_p, &own_n) } else { (&own_n, &own_p) };
                let (ka, kb) = if p_is_a { (tp, tn) } else { (tn, tp) };
                let fits = |chk: &Checker, x0: i64, h: i64| -> bool {
                    let (a, b) = cbump(x0, x0 + span, ya, d, sg, h, c);
                    let ok = |pts: &[(i64, i64); 8], net: NetId, pid: u32, own: &[(Shape, usize)], keep: usize| {
                        let skip: HashSet<usize> = [keep].into_iter().collect();
                        pts.windows(2).all(|s| {
                            let (u, v) = (wor(s[0].0, s[0].1), wor(s[1].0, s[1].1));
                            let ends = [wor(pts[0].0, pts[0].1), wor(pts[7].0, pts[7].1)];
                            seg_ok(chk, pid, layer, u, v, net) && own_clear(own, &Shape::Capsule { a: u, b: v, r: (wd + 1) / 2 }, wd / 2 + 1000, &skip, &ends, wd)
                        })
                    };
                    ok(&a, na_, pa_, oa, ka) && ok(&b, nb_, pb_, ob, kb)
                };
                let mut bumps: Vec<(i64, i64)> = Vec::new();
                let mut r = rem;
                let mut x = ov0 + if dg && (ov0 - ya) % 2 != 0 { 1 } else { 0 };
                let mut tried = 0usize;
                while r > 1000.0 && x + span <= ov1 {
                    tried += 1;
                    if !fits(chk, x, hmin) {
                        x += 5 * hq;
                        continue;
                    }
                    // tallest legal height (bisection on hq steps), then no taller than the rest needs
                    let (mut lo, mut hi) = (hmin, hmax.max(hmin));
                    if fits(chk, x, hi) {
                        lo = hi;
                    }
                    while hi - lo > hq {
                        let mid = (lo + hi) / 2 / hq * hq;
                        if mid <= lo {
                            break;
                        }
                        if fits(chk, x, mid) {
                            lo = mid;
                        } else {
                            hi = mid;
                        }
                    }
                    let h_need = up(((r / sc + 4.0 * c as f64 * (2.0 - SQRT_2)) / 2.0).ceil() as i64, if dg { 2 } else { 1 });
                    let h = lo.min(h_need.max(hmin));
                    if gain(h) > r + 1000.0 && gain(h) - r > ceil(&quants[&p]).min(ceil(&quants[&n])) - (rem - r) {
                        break;
                    }
                    bumps.push((x, h));
                    r -= gain(h);
                    x += span + space;
                }
                let got = rem - r;
                if debug_on() {
                    eprintln!("DEBUG pair {} {} run T{} T{} frame {} side {} overlap {:.0} positions {} bumps {} gain {:.0}", p, n, tp, tn, k, sg, (ov1 - ov0) as f64 * sc, tried, bumps.len(), got);
                }
                if got > best.0 {
                    best = (got, sg, bumps);
                }
            }
            w.unlift(chk, tp);
            w.unlift(chk, tn);
            let (_, sg, mut bumps) = best;
            let mut tries = 0;
            while !bumps.is_empty() && tries < 2 {
                tries += 1;
                let p_is_a = (yp - yn) * sg > 0;
                let ya = if p_is_a { yp } else { yn };
                // the new polylines of A and B: base ends with the bumps in between, in run order
                let (ta_, tb_) = if p_is_a { (&ta, &tb) } else { (&tb, &ta) };
                let line = |tr: &Track, is_a: bool| -> Vec<Pt> {
                    let (s, e) = (loc(tr.a), loc(tr.b));
                    let fwd = s.0 < e.0;
                    let mut pts: Vec<(i64, i64)> = vec![s];
                    let mut mid: Vec<(i64, i64)> = Vec::new();
                    for &(x0, h) in &bumps {
                        let (a, b) = cbump(x0, x0 + span, ya, d, sg, h, c);
                        mid.extend_from_slice(if is_a { &a } else { &b });
                    }
                    if !fwd {
                        mid.reverse();
                    }
                    pts.extend(mid);
                    pts.push(e);
                    simplify(pts.into_iter().map(|q| wor(q.0, q.1)).collect())
                };
                let la = line(ta_, true);
                let lb = line(tb_, false);
                let (ka, kb) = if p_is_a { (tp, tn) } else { (tn, tp) };
                let (na_, nb_) = if p_is_a { (p, n) } else { (n, p) };
                w.remove_track(chk, ka);
                w.remove_track(chk, kb);
                let mut new_a = Vec::new();
                let mut new_b = Vec::new();
                for s in la.windows(2) {
                    new_a.push(w.add_track(chk, na_, layer, ta_.width, s[0], s[1], "M"));
                }
                for s in lb.windows(2) {
                    new_b.push(w.add_track(chk, nb_, layer, tb_.width, s[0], s[1], "M"));
                }
                let st1 = pair_state(chk, w, p, n, &rules);
                let added: f64 = bumps.iter().map(|&(_, h)| gain(h)).sum();
                if debug_on() {
                    eprintln!("DEBUG pair {} {} run T{} T{} side {} bumps {} added {:.0} coupling {:?} -> {:?} unc_max {:?}", p, n, tp, tn, sg, bumps.len(), added, st0, st1, rules.unc_max);
                }
                if pair_ok(st0, st1, &rules) {
                    for (net, old, newt) in [(na_, ka, &new_a), (nb_, kb, &new_b)] {
                        if let Some(qs) = quants.get_mut(&net) {
                            for q in qs.iter_mut() {
                                if q.set.as_ref().map_or(true, |s| s.contains(&old)) {
                                    q.total += added;
                                }
                                if let Some(s) = q.set.as_mut() {
                                    if s.remove(&old) {
                                        s.extend(newt.iter().copied());
                                    }
                                }
                            }
                        }
                    }
                    rem -= added;
                    added_total += added;
                    nb_total += bumps.len();
                    st0 = st1;
                    break;
                }
                for &t in new_a.iter().chain(new_b.iter()) {
                    w.remove_track(chk, t);
                }
                w.revive(chk, ka);
                w.revive(chk, kb);
                // over the uncoupled budget: as many bumps as fit in it (the same uncoupled cost per bump)
                let per = (st1.0 - st0.0) as f64 / bumps.len() as f64;
                let room = rules.unc_max.map_or(0, |m| m.max(st0.0)) - st0.0;
                let k = if st1.1 <= st0.1 + 1000 && per > 0.0 { ((room as f64 / per).floor() as usize).min(bumps.len() - 1) } else { 0 };
                bumps.truncate(k);
            }
        }
        let s = if rem <= 1000.0 { format!("pair_tuned:{}b", nb_total) } else if added_total > 0.0 { format!("pair_short:{}b:{:.2}mm", nb_total, rem * 1e-6) } else { format!("pair_no_room:{}runs", runs.len()) };
        status.insert(p, s.clone());
        status.insert(n, s);
    }
    status
}

// ------------------------------------------------------------------------------------------------ reports, CLI

fn fmt_q(q: &[QVal], b: &Board) -> String {
    let mut s = String::new();
    for x in q {
        let _ = writeln!(s, "Q {} {} {} {} {} {:.0} {} {}", x.fam, x.k, x.name.replace(' ', "_"), x.net, b.nets[x.net as usize].name.replace(' ', "%20"), x.total, x.min.map_or("-".into(), |v| v.to_string()), x.max.map_or("-".into(), |v| v.to_string()));
    }
    s
}

fn fmt_verdicts(v: &[RuleVerdict]) -> String {
    let mut s = String::new();
    for r in v {
        let _ = writeln!(s, "VERDICT {} {} {} nets={} bad={} spread={:.0} max={}", r.fam, r.k, r.name.replace(' ', "_"), r.nets, r.bad.len(), r.spread, r.max.map_or("-".into(), |v| v.to_string()));
    }
    s
}

fn read_board(path: &str) -> Result<Board, String> {
    Board::read(path)
}

/// The untune of every group member (pattern or geometric), with the extra passes for interleaved meanders.
fn untune_all(chk: &mut Checker, w: &mut Work, groups: &Groups, pats: Option<&Patterns>, par: &Params, pairs: &HashSet<NetId>) -> Vec<UntuneNet> {
    let mut stats = Vec::new();
    // PCBR_UNTUNE_GHOST=1: the first pass over the nets keeps every removed piece of human copper in the
    // checker, so that a shortcut cannot take the room another net's removed meander had in the human's
    // layout (H20 DQ10: the lane's other DQ nets cut across its loop); the later passes (interleaved
    // meanders) run without. Diagnostic only (it uses the human's layout), never in a result table.
    // (PCBR_UNTUNE_GHOST=2: in every pass; a section whose shortcut needs that room keeps its human meander)
    let ghost_env = std::env::var("PCBR_UNTUNE_GHOST").unwrap_or_default();
    w.ghost_mode = ghost_env == "1" || ghost_env == "2";
    // differential pairs keep their (coupled) human tuning unless PCBR_TUNE_PAIRS (or PCBR_TUNE_UNTUNE_PAIRS) is set;
    // then each pair's copper and coupling are noted first, for the check at the end
    let untune_pairs = pairs_on() || std::env::var_os("PCBR_TUNE_UNTUNE_PAIRS").is_some();
    let hum_all = if untune_pairs { human_sets(w, groups) } else { HashMap::new() };
    let pre: Vec<(NetId, NetId, PairRules, HashSet<usize>, (i64, i64))> = if untune_pairs {
        member_pairs(&chk.board, groups)
            .into_iter()
            .map(|(p, n, r)| {
                let set: HashSet<usize> = w.tracks_of(p).into_iter().chain(w.tracks_of(n)).collect();
                let st = pair_state(chk, w, p, n, &r);
                (p, n, r, set, st)
            })
            .collect()
    } else {
        Vec::new()
    };
    for net in groups.member_nets() {
        if pairs.contains(&net) && !untune_pairs {
            stats.push(UntuneNet { net, skipped: "pair".into(), ..Default::default() });
            continue;
        }
        if let Some(p) = pats {
            // boards with pattern objects: exactly the human's patterns are removed
            stats.push(untune_net_patterns(chk, w, net, p, None));
            continue;
        }
        stats.push(untune_net(chk, w, net, par));
    }
    if ghost_env != "2" {
        w.clear_ghosts(chk);
    }
    if pats.is_none() {
        // more passes over all nets: interleaved meanders of neighbours block each other's shortcuts until
        // one of them is gone
        for _pass in 0..6 {
            let mut progress = false;
            for s in stats.iter_mut().filter(|s| s.skipped.is_empty()) {
                let s2 = untune_net(chk, w, s.net, par);
                progress |= s2.sections > 0;
                s.sections += s2.sections;
                s.removed += s2.removed;
                s.tests += s2.tests;
            }
            if !progress {
                break;
            }
        }
    }
    if let Some(p) = pats {
        // more passes: a base line can be blocked by a neighbour's interleaved meander (or a pair partner's)
        // until that one is gone
        for _pass in 0..8 {
            let mut progress = false;
            for s in stats.iter_mut().filter(|s| s.skipped.contains("illegal")) {
                let s2 = untune_net_patterns(chk, w, s.net, p, None);
                progress |= s2.sections > 0;
                merge_untune(s, s2);
            }
            if !progress {
                break;
            }
        }
        untune_patterns_joint(chk, w, p, &mut stats);
        // last: the geometric untune inside the member runs that still have no straight base
        for s in stats.iter_mut().filter(|s| s.skipped.contains("illegal") || s.skipped.contains("joint_rolled_back")) {
            let s2 = untune_net_patterns(chk, w, s.net, p, Some(par));
            merge_untune(s, s2);
        }
    }
    w.clear_ghosts(chk);
    // a pair whose untuned copper couples worse than the human's (a new out-of-window coupled piece, or uncoupled
    // over the rule) gets its human copper back
    for (p, n, r, _set, st0) in &pre {
        let st1 = pair_state(chk, w, *p, *n, r);
        if pair_ok(*st0, st1, r) {
            continue;
        }
        let extra = restore_human(chk, w, &[*p, *n], &hum_all);
        for s in stats.iter_mut().filter(|s| s.net == *p || s.net == *n) {
            s.sections = 0;
            s.removed = 0.0;
            s.skipped = format!("pair_rolled_back:unc{:.2}->{:.2}:gapbad{:.2}->{:.2}", st0.0 as f64 * 1e-6, st1.0 as f64 * 1e-6, st0.1 as f64 * 1e-6, st1.1 as f64 * 1e-6);
        }
        mark_human(&mut stats, &extra);
    }
    stats
}

/// Every member's input copper (the human's), per net.
fn human_sets(w: &Work, g: &Groups) -> HashMap<NetId, HashSet<usize>> {
    g.member_nets().into_iter().map(|n| (n, w.tracks_of(n).into_iter().collect())).collect()
}

/// Gives `nets` their human copper back (`hum`: every member's input tracks), then every other member whose untuned
/// copper conflicts with copper given back, until nothing conflicts (the human's layout is legal with itself).
/// Returns the nets given back besides `nets`.
fn restore_human(chk: &mut Checker, w: &mut Work, nets: &[NetId], hum: &HashMap<NetId, HashSet<usize>>) -> Vec<NetId> {
    let mut queue: Vec<NetId> = nets.to_vec();
    let mut done: HashSet<NetId> = HashSet::new();
    let mut extra = Vec::new();
    while let Some(net) = queue.pop() {
        if !done.insert(net) {
            continue;
        }
        let Some(hs) = hum.get(&net) else { continue };
        for t in w.tracks_of(net) {
            if !hs.contains(&t) {
                w.remove_track(chk, t);
            }
        }
        let mut back = Vec::new();
        for &t in hs {
            if !w.cur[t].alive {
                w.revive(chk, t);
                back.push(t);
            }
        }
        if back.is_empty() {
            continue;
        }
        let by_id: HashMap<ItemId, usize> = w.cur.iter().enumerate().filter(|(_, c)| c.alive).map(|(i, c)| (c.id, i)).collect();
        for t in back {
            let tr = w.cur[t].t.clone();
            let pid = w.synth_profile(chk, tr.net, tr.width);
            for c in chk.legal_segment(pid, tr.layer, tr.a, tr.b, tr.net) {
                let Conflict::Routed(id, _) = c else { continue };
                let Some(&ci) = by_id.get(&id) else { continue };
                let y = w.cur[ci].t.net;
                if !done.contains(&y) && !queue.contains(&y) && hum.get(&y).is_some_and(|h| !h.contains(&ci)) {
                    queue.push(y);
                    extra.push(y);
                }
            }
        }
    }
    extra
}

/// Untune stats of members given their human copper back for a pair.
fn mark_human(stats: &mut [UntuneNet], nets: &[NetId]) {
    for s in stats.iter_mut().filter(|s| nets.contains(&s.net)) {
        s.sections = 0;
        s.removed = 0.0;
        s.skipped = "human_for_pair".into();
    }
}

/// Step 3 in the untune: a pair stays untuned only where the coupled tuner gets it back to its targets. The tune stage
/// tunes the pairs first, in this order, on this layout and with the same bands, so this is its result; the bumps are
/// taken out again here, and a pair the tuner cannot finish keeps the human's copper (`hum`), as without step 3. A
/// pair given its human copper back can raise its group's targets, so this repeats until no pair goes back.
/// Returns (pairs kept untuned that the tuner finishes, pairs given their human copper back).
fn pairs_keep_tunable(chk: &mut Checker, w: &mut Work, g: &Groups, par: &Params, hum_all: &HashMap<NetId, HashSet<usize>>, stats: &mut [UntuneNet], bands: &[Band]) -> (usize, usize) {
    let hum: Vec<(NetId, NetId, HashSet<usize>)> = member_pairs(&chk.board, g)
        .into_iter()
        .map(|(p, n, _)| (p, n, hum_all.get(&p).into_iter().chain(hum_all.get(&n)).flatten().copied().collect()))
        .collect();
    let restore = |chk: &mut Checker, w: &mut Work, p: NetId, n: NetId, to: &HashSet<usize>| {
        for t in w.tracks_of(p).into_iter().chain(w.tracks_of(n)) {
            if !to.contains(&t) {
                w.remove_track(chk, t);
            }
        }
        for &t in to {
            w.revive(chk, t);
        }
    };
    set_bands(bands.to_vec());
    let (mut n_ok, mut n_back) = (0usize, 0usize);
    for _round in 0..8 {
        let mut quants = build_quants(&mut chk.board, &w.to_routes("eval"), g, par);
        let mut keep: Vec<(NetId, NetId, HashSet<usize>)> = Vec::new();
        let back0 = n_back;
        n_ok = 0;
        for (p, n, hset) in &hum {
            let snap: HashSet<usize> = w.tracks_of(*p).into_iter().chain(w.tracks_of(*n)).collect();
            if snap == *hset {
                continue; // human copper (not untuned, or given back)
            }
            let st = tune_pairs(chk, w, g, &mut quants, Some(*p));
            match st.get(p) {
                Some(s) if !s.starts_with("pair_tuned") => {
                    let extra = restore_human(chk, w, &[*p, *n], hum_all);
                    n_back += 1;
                    for x in stats.iter_mut().filter(|x| x.net == *p || x.net == *n) {
                        x.sections = 0;
                        x.removed = 0.0;
                        x.skipped = format!("pair_kept_human:{}", s);
                    }
                    mark_human(stats, &extra);
                }
                Some(_) => {
                    n_ok += 1;
                    keep.push((*p, *n, snap));
                }
                None => {}
            }
        }
        for (p, n, snap) in &keep {
            restore(chk, w, *p, *n, snap);
        }
        if n_back == back0 {
            break;
        }
    }
    set_bands(Vec::new());
    (n_ok, n_back)
}

/// PAIR report lines: per member pair its lengths and KiCad coupling now.
fn fmt_pairs(chk: &Checker, w: &Work, g: &Groups, tag: &str) -> String {
    let mut s = String::new();
    let len = |net: NetId| w.tracks_of(net).iter().map(|&t| dist(w.cur[t].t.a, w.cur[t].t.b)).sum::<f64>();
    for (p, n, r) in member_pairs(&chk.board, g) {
        let (unc, bad) = pair_state(chk, w, p, n, &r);
        let _ = writeln!(s, "{} {} {} {} len_p={:.0} len_n={:.0} unc={} unc_max={} gapbad={} skew_max={}", tag, p, n, chk.board.nets[p as usize].name.replace(' ', "%20"), len(p), len(n), unc, r.unc_max.map_or("-".into(), |v| v.to_string()), bad, r.skew_max.map_or("-".into(), |v| v.to_string()));
    }
    s
}

/// `untune|tune|eval` arms for the scratch driver (later `pcbr tune`). Exit 0 ok, 1 some group not clean, 2 usage, 3 input error.
pub fn cli(argv: &[String]) -> u8 {
    let mut pos: Vec<String> = Vec::new();
    let mut report: Option<String> = None;
    let mut patterns: Option<String> = None;
    let mut tl = 0.0;
    let mut reserve_out: Option<String> = None;
    let mut reserve_in: Option<String> = None;
    let mut fixed_in: Option<String> = None;
    let mut short_in: Option<String> = None;
    let mut nets_sel: Option<Vec<NetId>> = None;
    let mut i = 0;
    while i < argv.len() {
        match argv[i].as_str() {
            "--report" => {
                i += 1;
                report = argv.get(i).cloned();
            }
            "--fixed" => {
                i += 1;
                fixed_in = argv.get(i).cloned();
            }
            "--short" => {
                i += 1;
                short_in = argv.get(i).cloned();
            }
            "--nets" => {
                i += 1;
                nets_sel = argv.get(i).map(|s| s.split(',').filter_map(|x| x.trim().parse::<NetId>().ok()).collect());
            }
            "--patterns" => {
                i += 1;
                patterns = argv.get(i).cloned();
            }
            "--time-limit" => {
                i += 1;
                tl = argv.get(i).and_then(|s| s.parse().ok()).unwrap_or(0.0);
            }
            "--reserve-out" => {
                i += 1;
                reserve_out = argv.get(i).cloned();
            }
            "--reserve" => {
                i += 1;
                reserve_in = argv.get(i).cloned();
            }
            s => pos.push(s.to_string()),
        }
        i += 1;
    }
    let usage = "usage: untune <board.pcbr> <in.routes> <groups.txt> <out.routes> [--report f] [--patterns patterns.txt] [--reserve-out bands.txt]\n       tune <board.pcbr> <in.routes> <groups.txt> <out.routes> [--report f] [--time-limit S] [--reserve bands.txt]\n       eval <board.pcbr> <in.routes> <groups.txt> [--report f]\n       room <board.pcbr> <in.routes> <groups.txt> [--report f]\n       reserve <board.pcbr> <in.routes> <groups.txt> <bands.txt> [--fixed pre.routes] [--short short.txt] [--report f]\n       access <board.pcbr> <pre.routes> <groups.txt> <only.txt> [--nets n,n] [--report f]\n       lanes <board.pcbr> <pre.routes> <groups.txt> <lanes_req.txt> [--report f]";
    if pos.is_empty() {
        eprintln!("{}", usage);
        return 2;
    }
    let t0 = std::time::Instant::now();
    let cmd = pos[0].clone();
    let need = if cmd == "eval" || cmd == "room" { 4 } else { 5 };
    if pos.len() < need {
        eprintln!("{}", usage);
        return 2;
    }
    let board = match read_board(&pos[1]) {
        Ok(b) => b,
        Err(e) => {
            eprintln!("tune: {}", e);
            return 3;
        }
    };
    let routes = match Routes::read(&pos[2]) {
        Ok(r) => r,
        Err(e) => {
            eprintln!("tune: {}", e);
            return 3;
        }
    };
    let groups = match Groups::read(&pos[3]) {
        Ok(g) => g,
        Err(e) => {
            eprintln!("tune: {}", e);
            return 3;
        }
    };
    let par = Params::default();
    let mut chk = Checker::new(board);
    let mut text = String::new();
    let rc;
    match cmd.as_str() {
        "audit" => {
            // the checker's full verdict on the routes, and for each violating track made here the verdict of the
            // query the tuner uses (legal_segment with its synthesized profile, the track itself out of the index)
            let mut c2 = Checker::new(chk.board.clone());
            let viol = c2.check_routes(&routes);
            let (ids, _) = chk.load_routes(&routes);
            let mut w = Work::new(&mut Checker::new(chk.board.clone()), &routes);
            for v in &viol {
                let _ = writeln!(text, "VIOL {} {} {} {}", v.rel, v.a, v.b, v.layer);
                for lab in [&v.a, &v.b] {
                    let Some(i) = lab.strip_prefix('T').and_then(|s| s.parse::<usize>().ok()) else { continue };
                    let t = routes.tracks[i].clone();
                    let sp = w.synth_profile(&mut chk, t.net, t.width);
                    let it = chk.remove(ids[i]);
                    let cf = chk.legal_segment(sp, t.layer, t.a, t.b, t.net);
                    let _ = writeln!(text, "  T{} net {} flags {} pid {} w {} ({},{})-({},{}) query: {:?}", i, t.net, t.flags, t.pid, t.width, t.a.x, t.a.y, t.b.x, t.b.y, cf);
                    if it.is_some() {
                        let mut r1 = Routes::new(routes.source, "audit");
                        r1.tracks.push(t.clone());
                        let (_n, _) = chk.load_routes(&r1);
                    }
                }
            }
            println!("RESULT stage=tune-audit violations={} seconds={:.2}", viol.len(), t0.elapsed().as_secs_f64());
            rc = if viol.is_empty() { 0 } else { 1 };
        }
        "eval" => {
            let q = evaluate(&mut chk.board, &routes, &groups);
            let v = verdicts(&q);
            text.push_str(&fmt_q(&q, &chk.board));
            text.push_str(&fmt_verdicts(&v));
            let bad: usize = v.iter().map(|r| r.bad.len()).sum();
            println!("RESULT stage=tune-eval rules={} bad_entries={} seconds={:.2}", v.len(), bad, t0.elapsed().as_secs_f64());
            rc = if bad == 0 { 0 } else { 1 };
        }
        "room" => {
            // T-M6-1's M6-2 trigger reading (TUNE_ROOM_DECISION.md §2): PCBR_TUNE_ROOM's ROOM lines on the routes as
            // given (members-first copper, before S4); nothing is changed or written but the report
            let mut w = Work::new(&mut chk, &routes);
            let pairs: HashSet<NetId> = chk.board.diff_pairs.iter().flat_map(|&(p, n)| [p, n]).collect();
            let s = room_owners(&mut chk, &mut w, &groups, &par, &pairs);
            text.push_str(&s);
            println!("RESULT stage=tune-room nets={} seconds={:.2}", s.lines().count(), t0.elapsed().as_secs_f64());
            rc = 0;
        }
        "access" => {
            // diagnostic (E's request 11-15): S3's pin access at the pins of an ONLY file, the routes loaded as fixed
            let txt = match std::fs::read_to_string(&pos[4]) {
                Ok(t) => t,
                Err(e) => {
                    eprintln!("tune: {}: {}", pos[4], e);
                    return 3;
                }
            };
            let mut pins: Vec<(NetId, u32)> = Vec::new();
            for ln in txt.lines() {
                let t: Vec<&str> = ln.split_whitespace().collect();
                if t.first() != Some(&"ONLY") || t.len() < 3 {
                    continue;
                }
                let Ok(net) = t[1].parse::<NetId>() else { continue };
                if nets_sel.as_ref().is_some_and(|v| !v.contains(&net)) {
                    continue;
                }
                for x in &t[2..] {
                    if let Ok(pid) = x.parse::<u32>() {
                        if (pid as usize) < chk.board.pads.len() {
                            pins.push((net, pid));
                        }
                    }
                }
            }
            let _ = chk.load_routes(&routes);
            let s = access_diag(&chk, &pins);
            text.push_str(&s);
            println!("RESULT stage=tune-access pins={} seconds={:.2}", pins.len(), t0.elapsed().as_secs_f64());
            rc = 0;
        }
        "lanes" => {
            // item 11 step 2 (ITEM11_A.md B1; groups_first.py PCBR_GROUPS_LANES=1): straight exit lanes from the
            // slots, the routes loaded as fixed; nothing is written but the report
            let txt = match std::fs::read_to_string(&pos[4]) {
                Ok(t) => t,
                Err(e) => {
                    eprintln!("tune: {}: {}", pos[4], e);
                    return 3;
                }
            };
            let (s, n, full, short, none) = lanes_cmd(&mut chk, &routes, &txt);
            text.push_str(&s);
            println!("RESULT stage=tune-lanes requests={} full={} short={} none={} seconds={:.2}", n, full, short, none, t0.elapsed().as_secs_f64());
            rc = 0;
        }
        "reserve" => {
            // M6-2 (TUNE_ROOM_DECISION.md §2, CROSS_TUNE_ROOM_A_on_B.md 2.2): bands with the members' unfixed copper
            // movable, their crossers (XING) and keep-outs (KOUT); the routes are not changed
            let mut fixed: HashSet<(NetId, LayerId, Pt, Pt)> = HashSet::new();
            if let Some(fp) = &fixed_in {
                match Routes::read(fp) {
                    Ok(fr) => {
                        for t in &fr.tracks {
                            fixed.insert((t.net, t.layer, t.a, t.b));
                        }
                        for v in &fr.vias {
                            fixed.insert((v.net, LayerId::MAX, v.p, v.p));
                        }
                    }
                    Err(e) => {
                        eprintln!("tune: {}", e);
                        return 3;
                    }
                }
            }
            // item 11 step 4, claim rule (ITEM11_A.md A1 level 1): `--short` lines `SHORT <net> <nm>`, the last S4's
            // shortfall per net (groups_first.py under PCBR_TUNE_CLAIM=1); without it nothing changes
            let mut short: Option<HashMap<NetId, f64>> = None;
            if let Some(sp) = &short_in {
                match std::fs::read_to_string(sp) {
                    Ok(txt) => {
                        let mut m: HashMap<NetId, f64> = HashMap::new();
                        for ln in txt.lines() {
                            let t: Vec<&str> = ln.split_whitespace().collect();
                            if t.len() >= 3 && t[0] == "SHORT" {
                                if let (Ok(n), Ok(v)) = (t[1].parse::<NetId>(), t[2].parse::<f64>()) {
                                    m.insert(n, v);
                                }
                            }
                        }
                        short = Some(m);
                    }
                    Err(e) => {
                        eprintln!("tune: {}: {}", sp, e);
                        return 3;
                    }
                }
            }
            let mut w = Work::new(&mut chk, &routes);
            let (s, nb, nx) = reserve_cmd(&mut chk, &mut w, &groups, &par, &fixed, short.as_ref());
            if let Err(e) = std::fs::write(&pos[4], &s) {
                eprintln!("tune: {}: {}", pos[4], e);
                return 3;
            }
            text.push_str(&s);
            println!("RESULT stage=tune-reserve bands={} xing={} seconds={:.2}", nb, nx, t0.elapsed().as_secs_f64());
            rc = 0;
        }
        "untune" => {
            let mut w = Work::new(&mut chk, &routes);
            let pairs: HashSet<NetId> = chk.board.diff_pairs.iter().flat_map(|&(p, n)| [p, n]).collect();
            let dl0 = length::drc_net_lengths(&chk.board, &routes);
            let pats = match &patterns {
                Some(p) => match Patterns::read(p) {
                    Ok(x) if !x.pats.is_empty() => Some(x),
                    Ok(_) => None,
                    Err(e) => {
                        eprintln!("tune: {}", e);
                        return 3;
                    }
                },
                None => None,
            };
            text.push_str(&fmt_pairs(&chk, &w, &groups, "PAIRH"));
            // the members' human copper (step 3: given back to a pair the coupled tuner cannot tune)
            let hum_all = human_sets(&w, &groups);
            let mut stats = untune_all(&mut chk, &mut w, &groups, pats.as_ref(), &par, &pairs);
            if std::env::var_os("PCBR_TUNE_ROOM").is_some() {
                let s = room_owners(&mut chk, &mut w, &groups, &par, &pairs);
                eprint!("{}", s);
                text.push_str(&s);
            }
            let mut bands_kept: Vec<Band> = Vec::new();
            if let Some(rp) = &reserve_out {
                // reservations (ARCH §3.3, A11) placed on this untuned layout; then the other nets' shortcuts are
                // routed around them (or the band yields)
                let (bands, rstat) = plan_reservations(&mut chk, &mut w, &groups, &par, &pairs);
                let mut s = String::new();
                for b in &bands {
                    if let Shape::Poly { pts, .. } = &b.s {
                        let _ = write!(s, "BAND {} {} {} {}", b.net, b.layer, b.clr, pts.len());
                        for p in pts {
                            let _ = write!(s, " {} {}", p.x, p.y);
                        }
                        s.push('\n');
                    }
                }
                for (n, d, a, p) in &rstat {
                    let _ = writeln!(s, "RES {} {} need={:.0} area={:.0} placed={:.0}", n, chk.board.nets[*n as usize].name.replace(' ', "%20"), d, a, p);
                    let _ = writeln!(text, "RES {} {} need={:.0} area={:.0} placed={:.0}", n, chk.board.nets[*n as usize].name.replace(' ', "%20"), d, a, p);
                }
                if let Err(e) = std::fs::write(rp, s) {
                    eprintln!("tune: {}: {}", rp, e);
                    return 3;
                }
                let nb = bands.len();
                let (na, ny, extra) = reroute_around(&mut chk, &mut w, &groups, &par, &pairs, &bands);
                for s in stats.iter_mut() {
                    s.removed -= extra.get(&s.net).copied().unwrap_or(0.0);
                }
                let placed: f64 = rstat.iter().map(|x| x.3).sum();
                let want: f64 = rstat.iter().map(|x| x.2).sum();
                let ea: f64 = extra.values().sum();
                let line = format!("RESERVE nets={} bands={} area_mm2={:.2} placed_mm2={:.2} around={} yielded={} around_extra_mm={:.2}", rstat.len(), nb, want * 1e-12, placed * 1e-12, na, ny, ea * 1e-6);
                println!("{}", line);
                let _ = writeln!(text, "{}", line);
                bands_kept = bands;
            }
            if pairs_on() {
                let (n_ok, n_back) = pairs_keep_tunable(&mut chk, &mut w, &groups, &par, &hum_all, &mut stats, &bands_kept);
                let line = format!("PAIRS untuned_and_tunable={} kept_human={}", n_ok, n_back);
                println!("{}", line);
                let _ = writeln!(text, "{}", line);
            }
            let out = w.to_routes("untune");
            if let Err(e) = out.write(&pos[4]) {
                eprintln!("tune: {}", e);
                return 3;
            }
            let dl1 = length::drc_net_lengths(&chk.board, &out);
            let q = evaluate(&mut chk.board, &out, &groups);
            for s in &stats {
                let _ = writeln!(text, "UNTUNE {} {} sections={} removed={:.0} before={:.0} after={:.0} skipped={}", s.net, chk.board.nets[s.net as usize].name.replace(' ', "%20"), s.sections, s.removed, dl0[s.net as usize], dl1[s.net as usize], if s.skipped.is_empty() { "-" } else { &s.skipped });
            }
            text.push_str(&fmt_pairs(&chk, &w, &groups, "PAIR"));
            text.push_str(&fmt_q(&q, &chk.board));
            text.push_str(&fmt_verdicts(&verdicts(&q)));
            let secs: usize = stats.iter().map(|s| s.sections).sum();
            let rem: f64 = stats.iter().map(|s| s.removed).sum();
            println!("RESULT stage=untune nets={} sections={} removed_mm={:.3} tracks={} seconds={:.2}", stats.len(), secs, rem * 1e-6, out.tracks.len(), t0.elapsed().as_secs_f64());
            rc = 0;
        }
        "tune" => {
            let mut w = Work::new(&mut chk, &routes);
            if let Some(rp) = &reserve_in {
                match read_bands(rp) {
                    Ok(b) => {
                        println!("RESERVE bands={}", b.len());
                        set_bands(b);
                    }
                    Err(e) => {
                        eprintln!("tune: {}", e);
                        return 3;
                    }
                }
            }
            let rep = tune(&mut chk, &mut w, &groups, &par, tl);
            set_bands(Vec::new());
            let out = w.to_routes("tune");
            if let Err(e) = out.write(&pos[4]) {
                eprintln!("tune: {}", e);
                return 3;
            }
            for nt in &rep.nets {
                let _ = write!(text, "TUNE {} {} status={} before={:.0} after={:.0} bumps={} segments={}", nt.net, chk.board.nets[nt.net as usize].name.replace(' ', "%20"), nt.status, nt.before, nt.after, nt.bumps, nt.segments);
                for e in &nt.q {
                    let _ = write!(text, " q={}{}:{:.0}:{:.0}:{:.0}:{:.0}", e.0, e.1, e.2, e.3, e.4, e.5);
                }
                text.push('\n');
            }
            let q = evaluate(&mut chk.board, &out, &groups);
            let v = verdicts(&q);
            text.push_str(&fmt_pairs(&chk, &w, &groups, "PAIR"));
            text.push_str(&fmt_q(&q, &chk.board));
            text.push_str(&fmt_verdicts(&v));
            let bad: usize = v.iter().map(|r| r.bad.len()).sum();
            let bumps: usize = rep.nets.iter().map(|n| n.bumps).sum();
            println!("RESULT stage=tune nets={} bumps={} bad_entries={} tracks={} audit_rollbacks={} seconds={:.2}", rep.nets.len(), bumps, bad, out.tracks.len(), rep.audit_rollbacks, t0.elapsed().as_secs_f64());
            rc = if bad == 0 { 0 } else { 1 };
        }
        _ => {
            eprintln!("{}", usage);
            return 2;
        }
    }
    if let Some(p) = report {
        if let Err(e) = std::fs::write(&p, text) {
            eprintln!("tune: {}: {}", p, e);
            return 3;
        }
    }
    rc
}
