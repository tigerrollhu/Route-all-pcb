//! S3 lattice A* (multi-source / multi-target, PathFinder costs). Owner: C.
//!
//! Two state models:
//! - `dir_states = true`: state = (node, incoming direction), direction 8 = none (source or after a via);
//!   turn costs are exact: 45° 0.1 p, 90° 0.5 p, 135° and reversal forbidden.
//! - `dir_states = false`: state = node; the turn cost is taken against the incoming direction of the
//!   node's best parent (the usual grid-router approximation); 135° turns cost 2 p instead of being forbidden,
//!   so that no path is lost. About 4x fewer pops.
//! Costs are in pitch units. Legality and conflicts come from an `Oracle` (exact tests against the checker).
//! Per-state data is one 16-byte record (stamp, g, parent, incoming direction) so that a relaxation
//! touches one cache line; per-node source/target marks likewise.
use crate::board::LayerId;
use crate::lattice::{Lattice, DIRS, DIR_LEN};
use std::cmp::Reverse;
use std::collections::BinaryHeap;

pub const NO_DIR: usize = 8;
const NONE: u32 = u32::MAX;
const SINK: u32 = u32::MAX - 1;

/// Move legality and conflicts. `None` = hard-illegal; `Some((profile, n))` = legal with n conflicting
/// foreign nets (negotiable). Via moves return the conflict count only.
pub trait Oracle {
    fn seg(&mut self, from: u32, to: u32, k: usize) -> Option<(u32, u16)>;
    fn via(&mut self, from: u32, to: u32) -> Option<u16>;
}

/// A probe a search calls while it runs (rung H EARLYFAIL, `PCBR_S3_EARLYFAIL`; detail.rs `EfHook`). The search asks
/// `next()` for the pops count of the next call and calls `probe` there while it has not reached a target; `true` ends
/// the search with `None`. With `ON = false` (`NoHook`, every caller of `search_bound`) the calls compile away.
pub trait Hook<O: ?Sized> {
    const ON: bool;
    /// pops count of the next probe (usize::MAX: none)
    fn next(&self) -> usize;
    /// The search has made `pops` pops and reached no target. `seen` reads its marks; `orc` is its oracle.
    fn probe(&mut self, pops: usize, seen: &Seen, orc: &mut O) -> bool;
}

/// The hook of every search but S3's plans: none.
pub struct NoHook;

impl<O: ?Sized> Hook<O> for NoHook {
    const ON: bool = false;
    #[inline(always)]
    fn next(&self) -> usize {
        usize::MAX
    }
    #[inline(always)]
    fn probe(&mut self, _: usize, _: &Seen, _: &mut O) -> bool {
        false
    }
}

/// A probe's read-only view of the running search: which nodes it has reached from a source.
pub struct Seen<'a> {
    src: &'a [Mark],
    st: &'a [St],
    cur: u32,
    ns: usize,
}

impl Seen<'_> {
    /// Node n carries this search's source mark, or one of its states was reached (stamped) in this search: there is
    /// a chain of accepted moves from a source to n.
    #[inline]
    pub fn reached(&self, n: u32) -> bool {
        let i = n as usize;
        self.src[i].stamp == self.cur || (0..self.ns).any(|d| self.st[i * self.ns + d].stamp == self.cur)
    }
}

/// A source or target: a lattice node with an extra cost (access stub length + its conflicts) and a tag.
#[derive(Clone, Copy, Debug)]
pub struct Endpoint {
    pub node: u32,
    pub cost: f32,
    pub tag: u32,
}

pub struct Spec<'a> {
    pub sources: &'a [Endpoint],
    pub targets: &'a [Endpoint],
    /// heuristic boxes (ix0, iy0, ix1, iy1), one per target group
    pub hboxes: &'a [(i64, i64, i64, i64)],
    /// conflicts forbidden
    pub strict: bool,
    pub pres_fac: f32,
    /// per-node history cost (pitch units), indexed by node
    pub hist: &'a [f32],
    /// via cost in pitch units; None = no vias
    pub via_cost: Option<f32>,
    /// layers a via may land on (signal layers)
    pub via_layers: &'a [LayerId],
    /// search window in lattice coordinates (inclusive)
    pub window: (i64, i64, i64, i64),
    pub max_pops: usize,
    /// heuristic weight (>= 1)
    pub hweight: f32,
    /// global-routing guide of the net (S2), if any
    pub guide: Option<GuideView<'a>>,
    /// a via may also follow another via (PCBR_S3_ZPOCKET's closure only, detail\pt.rs zp_label_x: with the default
    /// state model a node keeps its cheapest arrival, so on boards with several spans a search that may not chain vias
    /// reaches a different set from each end; with it the closure reaches every node a search from either end does).
    /// false: the search as before
    pub via_chain: bool,
}

/// A net's S2 guide as seen by the search: bitsets over (layer * ncells + gcell).
#[derive(Clone, Copy)]
pub struct GuideView<'a> {
    /// gcell column per lattice column, gcell row * gx per lattice row
    pub cx: &'a [u32],
    pub cy: &'a [u32],
    pub ncells: u32,
    /// inside: move factor `inside[layer]`; outside: `out[layer]`
    pub soft: &'a [u64],
    /// corridor the search may not leave (empty = no corridor)
    pub hard: &'a [u64],
    pub inside: &'a [f32],
    pub out: &'a [f32],
}

#[inline]
fn bit(b: &[u64], i: u32) -> bool {
    b[(i >> 6) as usize] & (1u64 << (i & 63)) != 0
}

#[derive(Clone, Debug)]
pub struct Found {
    /// nodes from the source node to the target node
    pub nodes: Vec<u32>,
    /// profile of the move that ends at nodes[i] (u32::MAX for a via move); profs[0] unused
    pub profs: Vec<u32>,
    pub src_tag: u32,
    pub tgt_tag: u32,
    pub cost: f32,
    pub pops: usize,
}

#[derive(Clone, Copy, Default)]
struct St {
    stamp: u32,
    g: f32,
    par: u32,
    din: u8,
    /// lattice length of the state's best path in 1/16 pitch (LEN16; a via adds 0). Read only by a capped search
    /// (`search_cap`, PCBR_LENCAP); it sits in the record's padding
    len: u16,
}

const _: () = assert!(std::mem::size_of::<St>() == 16);

/// Move lengths in 1/16 pitch for the length ceiling (ITEM11_B.md A1): 16 straight, 23 diagonal.
#[inline]
fn len16(k: usize) -> u16 {
    if DIR_LEN[k] > 1.0 {
        23
    } else {
        16
    }
}

#[derive(Clone, Copy, Default)]
struct Mark {
    stamp: u32,
    cost: f32,
    tag: u32,
}

/// Reusable search buffers (generation-stamped, never cleared).
pub struct Astar {
    ns: usize,
    st: Vec<St>,
    src: Vec<Mark>,
    tgt: Vec<Mark>,
    cur: u32,
    heap: BinaryHeap<(Reverse<u32>, u32, u32)>,
    pub total_pops: u64,
    /// heap pushes and heuristic box evaluations (work-clock counters)
    pub total_push: u64,
    pub total_hb: u64,
    /// heuristic per lattice xy for the current search (stamp, h); used when a search has many boxes
    hc: Vec<(u32, f32)>,
}

/// Searches with more heuristic boxes than this cache h per lattice xy (h depends on xy only).
const HC_MIN: usize = 4;

#[inline]
fn octile(dx: i64, dy: i64) -> f32 {
    let (a, b) = if dx > dy { (dx, dy) } else { (dy, dx) };
    a as f32 + (std::f32::consts::SQRT_2 - 1.0) * b as f32
}

#[inline]
fn turn_cost(din: usize, k: usize, exact: bool) -> Option<f32> {
    if din == NO_DIR {
        return Some(0.0);
    }
    match (k + 8 - din) % 8 {
        0 => Some(0.0),
        1 | 7 => Some(0.1),
        2 | 6 => Some(0.5),
        3 | 5 => {
            if exact {
                None
            } else {
                Some(2.0)
            }
        }
        _ => None,
    }
}

/// Direction index of the unit step (dx, dy).
#[inline]
pub fn dir_of(dx: i64, dy: i64) -> Option<usize> {
    DIRS.iter().position(|&d| d == (dx.signum(), dy.signum()))
}

impl Astar {
    pub fn new(nnodes: usize, dir_states: bool) -> Astar {
        let ns = if dir_states { 9 } else { 1 };
        Astar { ns, st: vec![St::default(); nnodes * ns], src: vec![Mark::default(); nnodes], tgt: vec![Mark::default(); nnodes], cur: 0, heap: BinaryHeap::new(), total_pops: 0, total_push: 0, total_hb: 0, hc: Vec::new() }
    }

    /// Did the last search give node n a cost (any of its states)? After a search that ran empty these are the nodes it
    /// popped: the component of its sources (PCBR_S3_ZPOCKET, detail\pt.rs zp_closure). Read only.
    pub fn reached(&self, n: u32) -> bool {
        let i = n as usize * self.ns;
        self.st[i..i + self.ns].iter().any(|s| s.stamp == self.cur)
    }

    /// Bytes held by the buffers.
    pub fn bytes(&self) -> usize {
        self.st.len() * std::mem::size_of::<St>() + (self.src.len() + self.tgt.len()) * std::mem::size_of::<Mark>()
    }

    fn bump(&mut self) {
        self.cur = self.cur.wrapping_add(1);
        if self.cur == 0 {
            self.st.iter_mut().for_each(|s| s.stamp = 0);
            self.src.iter_mut().for_each(|s| s.stamp = 0);
            self.tgt.iter_mut().for_each(|s| s.stamp = 0);
            self.hc.iter_mut().for_each(|s| s.0 = 0);
            self.cur = 1;
        }
    }

    #[inline]
    fn h(lat: &Lattice, spec: &Spec, n: u32) -> f32 {
        let (x, y) = lat.xy_of(n);
        let (x, y) = (x as i64, y as i64);
        let mut best = f32::MAX;
        for &(x0, y0, x1, y1) in spec.hboxes {
            let dx = (x0 - x).max(x - x1).max(0);
            let dy = (y0 - y).max(y - y1).max(0);
            let v = octile(dx, dy);
            if v < best {
                best = v;
            }
        }
        if best == f32::MAX {
            0.0
        } else {
            best * spec.hweight
        }
    }

    /// h of a node, cached per xy within a search when there are many boxes (same values either way).
    #[inline]
    fn hval(&mut self, lat: &Lattice, spec: &Spec, node: u32) -> f32 {
        if spec.hboxes.len() <= HC_MIN {
            self.total_hb += spec.hboxes.len() as u64;
            return Self::h(lat, spec, node);
        }
        let nxy = lat.nxy() as usize;
        if self.hc.len() < nxy {
            self.hc.resize(nxy, (0, 0.0));
        }
        let xy = node as usize % nxy;
        let e = self.hc[xy];
        if e.0 == self.cur {
            return e.1;
        }
        let v = Self::h(lat, spec, node);
        self.total_hb += spec.hboxes.len() as u64;
        self.hc[xy] = (self.cur, v);
        v
    }

    /// Unweighted octile distance (pitches) from node n to the nearest heuristic box: the length ceiling's h0.
    #[inline]
    fn h0(&mut self, lat: &Lattice, spec: &Spec, n: u32) -> f32 {
        self.total_hb += spec.hboxes.len() as u64;
        let (x, y) = lat.xy_of(n);
        let (x, y) = (x as i64, y as i64);
        let mut best = f32::MAX;
        for &(x0, y0, x1, y1) in spec.hboxes {
            let dx = (x0 - x).max(x - x1).max(0);
            let dy = (y0 - y).max(y - y1).max(0);
            best = best.min(octile(dx, dy));
        }
        if best == f32::MAX {
            0.0
        } else {
            best
        }
    }

    #[inline]
    #[allow(clippy::too_many_arguments)]
    fn relax(&mut self, lat: &Lattice, spec: &Spec, ns_state: usize, ng: f32, from_st: u32, node: u32, d: usize, len: u16) {
        let cur = self.cur;
        let s = &mut self.st[ns_state];
        if s.stamp != cur || ng < s.g {
            s.stamp = cur;
            s.g = ng;
            s.par = from_st;
            s.din = d as u8;
            s.len = len;
            let f = ng + self.hval(lat, spec, node);
            self.total_push += 1;
            self.heap.push((Reverse(f.to_bits()), ns_state as u32, ng.to_bits()));
        }
    }

    /// Multi-source multi-target A*. Returns the cheapest path found, or None.
    pub fn search<O: Oracle>(&mut self, lat: &Lattice, spec: &Spec, orc: &mut O) -> Option<Found> {
        self.search_cap(lat, spec, orc, None)
    }

    /// `search` with a length ceiling (PCBR_LENCAP; ITEM11_B.md A1, B's `Spec.len_cap` as an argument so that the
    /// other stages' Spec literals stay as they are): a lattice move is skipped, before the oracle is asked, when the
    /// path's lattice length after it plus the unweighted octile distance to the target boxes exceeds `len_cap`
    /// (pitches). A via adds no length and keeps h0, so it is not tested. None: `search` exactly.
    pub fn search_cap<O: Oracle>(&mut self, lat: &Lattice, spec: &Spec, orc: &mut O, len_cap: Option<f32>) -> Option<Found> {
        self.search_bound(lat, spec, orc, len_cap, None)
    }

    /// `search_cap` that also stops when the popped key g + h exceeds `f_cap` (rung H SIDE, escape.rs search_side: with
    /// hweight 1 the key is a lower bound of every path through the state, so no path of cost <= f_cap is cut). None:
    /// `search_cap` exactly.
    pub fn search_bound<O: Oracle>(&mut self, lat: &Lattice, spec: &Spec, orc: &mut O, len_cap: Option<f32>, f_cap: Option<f32>) -> Option<Found> {
        self.search_hooked(lat, spec, orc, len_cap, f_cap, &mut NoHook)
    }

    /// `search_bound` with a probe (`Hook`): after the pops count `hook.next()`, while no target has been reached, the
    /// hook runs; when it returns true the search ends there with None. The hook reads the search's marks only and
    /// writes nothing of its state, so a probe that returns false leaves the search exactly as it was. `NoHook`:
    /// `search_bound` exactly.
    pub fn search_hooked<O: Oracle, H: Hook<O>>(&mut self, lat: &Lattice, spec: &Spec, orc: &mut O, len_cap: Option<f32>, f_cap: Option<f32>, hook: &mut H) -> Option<Found> {
        self.bump();
        let cur = self.cur;
        let ns = self.ns;
        let exact = ns == 9;
        self.heap.clear();
        for t in spec.targets {
            let m = &mut self.tgt[t.node as usize];
            if m.stamp != cur || t.cost < m.cost {
                *m = Mark { stamp: cur, cost: t.cost, tag: t.tag };
            }
        }
        for s in spec.sources {
            let m = &mut self.src[s.node as usize];
            if m.stamp != cur || s.cost < m.cost {
                *m = Mark { stamp: cur, cost: s.cost, tag: s.tag };
            }
        }
        for s in spec.sources {
            let n = s.node as usize;
            let m = self.src[n];
            if m.cost != s.cost || m.tag != s.tag {
                continue;
            }
            let stx = if exact { n * 9 + NO_DIR } else { n };
            if self.st[stx].stamp == cur && self.st[stx].g <= s.cost {
                continue;
            }
            self.relax(lat, spec, stx, s.cost, NONE, s.node, NO_DIR, 0);
        }
        let (wx0, wy0, wx1, wy1) = spec.window;
        let mut sink_g = f32::MAX;
        let mut sink_par = NONE;
        let mut pops = 0usize;
        let mut next_t = if H::ON { hook.next() } else { usize::MAX };
        while let Some((Reverse(fb), stx, gb)) = self.heap.pop() {
            if let Some(fc) = f_cap {
                if f32::from_bits(fb) > fc {
                    break;
                }
            }
            if stx == SINK {
                if f32::from_bits(gb) > sink_g {
                    continue;
                }
                break;
            }
            let su = stx as usize;
            let g = f32::from_bits(gb);
            let me = self.st[su];
            if g > me.g {
                continue;
            }
            pops += 1;
            if pops > spec.max_pops {
                break;
            }
            if H::ON && pops == next_t {
                if sink_par == NONE {
                    let seen = Seen { src: &self.src, st: &self.st, cur, ns };
                    if hook.probe(pops, &seen, orc) {
                        break;
                    }
                }
                next_t = hook.next();
            }
            let n = (su / ns) as u32;
            let din = if exact { su % 9 } else { me.din as usize };
            // target?
            let tm = self.tgt[n as usize];
            if tm.stamp == cur {
                let tg = g + tm.cost;
                if tg < sink_g {
                    sink_g = tg;
                    sink_par = stx;
                    self.heap.push((Reverse(tg.to_bits()), SINK, tg.to_bits()));
                }
            }
            // lattice moves
            let (x, y) = lat.xy_of(n);
            let l = lat.layer_of(n);
            let lb = spec.guide.map(|gv| l as u32 * gv.ncells).unwrap_or(0);
            for k in 0..8 {
                let Some(tc) = turn_cost(din, k, exact) else { continue };
                let qx = x as i64 + DIRS[k].0;
                let qy = y as i64 + DIRS[k].1;
                if qx < wx0 || qy < wy0 || qx > wx1 || qy > wy1 || !lat.valid(qx, qy) {
                    continue;
                }
                let gf = match &spec.guide {
                    None => 1.0,
                    Some(gv) => {
                        let bi = lb + gv.cy[qy as usize] + gv.cx[qx as usize];
                        if !gv.hard.is_empty() && !bit(gv.hard, bi) {
                            continue;
                        }
                        if bit(gv.soft, bi) {
                            gv.inside[l as usize]
                        } else {
                            gv.out[l as usize]
                        }
                    }
                };
                let nb = (n as i64 + DIRS[k].1 * lat.nx as i64 + DIRS[k].0) as u32;
                let nst = if exact { nb as usize * 9 + k } else { nb as usize };
                // cheap pre-test before the oracle: is there any chance to improve?
                let base = g + DIR_LEN[k] + tc;
                let o = self.st[nst];
                if o.stamp == cur && o.g <= base {
                    continue;
                }
                let nlen = me.len.saturating_add(len16(k));
                if let Some(cap) = len_cap {
                    if nlen as f32 / 16.0 + self.h0(lat, spec, nb) > cap {
                        continue;
                    }
                }
                let Some((_p, ncf)) = orc.seg(n, nb, k) else { continue };
                if ncf > 0 && spec.strict {
                    continue;
                }
                let ng = g + DIR_LEN[k] * (gf + spec.hist[nb as usize]) + tc + spec.pres_fac * ncf as f32;
                self.relax(lat, spec, nst, ng, stx, nb, k, nlen);
            }
            // vias: not straight after another via (unless the spec chains them)
            if let Some(vc) = spec.via_cost {
                if din != NO_DIR || me.par == NONE || spec.via_chain {
                    let c0 = spec.guide.map(|gv| gv.cy[y as usize] + gv.cx[x as usize]).unwrap_or(0);
                    for &l2 in spec.via_layers {
                        if l2 == l {
                            continue;
                        }
                        if let Some(gv) = &spec.guide {
                            if !gv.hard.is_empty() && !bit(gv.hard, l2 as u32 * gv.ncells + c0) {
                                continue;
                            }
                        }
                        let nb = lat.on_layer(n, l2);
                        let nst = if exact { nb as usize * 9 + NO_DIR } else { nb as usize };
                        let base = g + vc;
                        let o = self.st[nst];
                        if o.stamp == cur && o.g <= base {
                            continue;
                        }
                        let Some(ncf) = orc.via(n, nb) else { continue };
                        if ncf > 0 && spec.strict {
                            continue;
                        }
                        let ng = base + spec.hist[nb as usize] + spec.pres_fac * ncf as f32;
                        self.relax(lat, spec, nst, ng, stx, nb, NO_DIR, me.len);
                    }
                }
            }
        }
        self.total_pops += pops as u64;
        if sink_par == NONE {
            return None;
        }
        // backtrace
        let mut states = Vec::new();
        let mut s = sink_par;
        while s != NONE {
            states.push(s);
            s = self.st[s as usize].par;
        }
        states.reverse();
        let nodes: Vec<u32> = states.iter().map(|&s| s / ns as u32).collect();
        let mut profs = vec![u32::MAX; nodes.len()];
        for i in 1..nodes.len() {
            let (a, b) = (nodes[i - 1], nodes[i]);
            if lat.layer_of(a) != lat.layer_of(b) {
                continue;
            }
            let (ax, ay) = lat.xy_of(a);
            let (bx, by) = lat.xy_of(b);
            if let Some(k) = dir_of(bx as i64 - ax as i64, by as i64 - ay as i64) {
                profs[i] = orc.seg(a, b, k).map(|(p, _)| p).unwrap_or(u32::MAX);
            }
        }
        let first = nodes[0] as usize;
        let last = *nodes.last().unwrap() as usize;
        Some(Found { src_tag: self.src[first].tag, tgt_tag: self.tgt[last].tag, nodes, profs, cost: sink_g, pops })
    }
}
