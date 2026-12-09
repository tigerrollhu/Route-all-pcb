//! S3 octilinear lattice (ARCH §1.4): per-board origin and pitch, node index
//! `layer*Nx*Ny + iy*Nx + ix`, lazily filled legal-move caches.
//! Owner: C.
use crate::board::{Board, LayerId};
use crate::geom::Pt;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU16, AtomicU8, Ordering::Relaxed};

/// The 8 lattice directions as unit steps in the board frame (y down): 0 = +x, 1 = (+1,+1), 2 = +y, ...
pub const DIRS: [(i64, i64); 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];
/// Move length in pitch units per direction.
pub const DIR_LEN: [f32; 8] = [1.0, std::f32::consts::SQRT_2, 1.0, std::f32::consts::SQRT_2, 1.0, std::f32::consts::SQRT_2, 1.0, std::f32::consts::SQRT_2];

/// Largest node count we allocate per board (all layers).
pub const MAX_NODES: u64 = 24_000_000;

#[derive(Clone, Debug)]
pub struct Lattice {
    pub origin: Pt,
    pub pitch: i64,
    pub nx: u32,
    pub ny: u32,
    pub nl: u8,
}

impl Lattice {
    #[inline]
    pub fn node(&self, layer: LayerId, ix: u32, iy: u32) -> u32 {
        layer as u32 * self.nx * self.ny + iy * self.nx + ix
    }
    #[inline]
    pub fn pos(&self, ix: u32, iy: u32) -> Pt {
        Pt::new(self.origin.x + ix as i64 * self.pitch, self.origin.y + iy as i64 * self.pitch)
    }
    #[inline]
    pub fn nxy(&self) -> u32 {
        self.nx * self.ny
    }
    /// Total node count (all layers).
    #[inline]
    pub fn len(&self) -> usize {
        self.nl as usize * self.nxy() as usize
    }
    #[inline]
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    #[inline]
    pub fn layer_of(&self, n: u32) -> LayerId {
        (n / self.nxy()) as LayerId
    }
    #[inline]
    pub fn xy_of(&self, n: u32) -> (u32, u32) {
        let r = n % self.nxy();
        (r % self.nx, r / self.nx)
    }
    #[inline]
    pub fn node_pos(&self, n: u32) -> Pt {
        let (x, y) = self.xy_of(n);
        self.pos(x, y)
    }
    /// The node at the same (ix, iy) on layer `l`.
    #[inline]
    pub fn on_layer(&self, n: u32, l: LayerId) -> u32 {
        n % self.nxy() + l as u32 * self.nxy()
    }
    /// Neighbour of `n` in direction k on the same layer.
    #[inline]
    pub fn step(&self, n: u32, k: usize) -> Option<u32> {
        let (x, y) = self.xy_of(n);
        let (dx, dy) = DIRS[k];
        let qx = x as i64 + dx;
        let qy = y as i64 + dy;
        if qx < 0 || qy < 0 || qx >= self.nx as i64 || qy >= self.ny as i64 {
            return None;
        }
        Some((n as i64 + dy * self.nx as i64 + dx) as u32)
    }
    /// Lattice coordinate (possibly outside the grid) of the largest lattice line <= v.
    #[inline]
    pub fn floor_ix(&self, x: i64) -> i64 {
        (x - self.origin.x).div_euclid(self.pitch)
    }
    #[inline]
    pub fn floor_iy(&self, y: i64) -> i64 {
        (y - self.origin.y).div_euclid(self.pitch)
    }
    /// Is (ix, iy) inside the grid?
    #[inline]
    pub fn valid(&self, ix: i64, iy: i64) -> bool {
        ix >= 0 && iy >= 0 && ix < self.nx as i64 && iy < self.ny as i64
    }
    /// Is p exactly a lattice point?
    #[inline]
    pub fn on_lattice(&self, p: Pt) -> bool {
        (p.x - self.origin.x).rem_euclid(self.pitch) == 0 && (p.y - self.origin.y).rem_euclid(self.pitch) == 0
    }

    /// Lattice for a whole board: pitch `floor_5um(min over routed profiles of (w + c)/2)`,
    /// origin aligned to the most common pad-centre residues so that as many pad centres as possible are nodes.
    pub fn for_board(b: &Board) -> Lattice {
        let nl = b.layers.len().max(1) as u8;
        let sig = b.signal_layers();
        let mut p0 = i64::MAX;
        for net in 1..b.nets.len() {
            if b.net_pads[net].len() < 2 {
                continue;
            }
            for &l in &sig {
                if let Some(pid) = b.default_profile(net as u32, l) {
                    let p = &b.profiles[pid as usize];
                    p0 = p0.min((p.width + p.clr) / 2);
                }
            }
        }
        if p0 == i64::MAX || p0 <= 0 {
            p0 = 250_000;
        }
        let mut pitch = (p0 / 5_000 * 5_000).max(25_000);
        // PCBR_PITCH_RULE=1 (experiment): the smallest pitch (1 um steps) at which two parallel tracks of
        // the narrowest profile two steps apart keep their clearance (checker tolerance eps). Rounded
        // down to 5 um they miss it by up to 10 um whenever (w + c) / 2 is not a multiple of 5 um (45 of
        // the 117 two-layer boards; 0665 / 0666: 105 um for 215.9 um), and parallel tracks need 3 steps.
        // Unchanged where (w + c) / 2 is a multiple of 5 um.
        if std::env::var("PCBR_PITCH_RULE").map_or(false, |v| v == "1") {
            let mut dmin = i64::MAX;
            for net in 1..b.nets.len() {
                if b.net_pads[net].len() < 2 {
                    continue;
                }
                for &l in &sig {
                    if let Some(pid) = b.default_profile(net as u32, l) {
                        let p = &b.profiles[pid as usize];
                        dmin = dmin.min(p.width + p.clr);
                    }
                }
            }
            if dmin != i64::MAX && dmin > 0 {
                let half = (dmin - b.rules.eps.max(0) + 1) / 2;
                pitch = ((half + 999) / 1_000 * 1_000).max(25_000);
            }
        }
        // PCBR_PITCH=<nm> (H's criterion-3 retry, h_pitch.py): lattice pitch override, >= 10 um; the
        // node-count bound below still applies
        if let Some(v) = std::env::var("PCBR_PITCH").ok().and_then(|s| s.trim().parse::<i64>().ok()) {
            if v >= 10_000 {
                pitch = v;
            }
        }
        let ext = if b.extent.is_empty() { crate::geom::BBox { x0: 0, y0: 0, x1: 1_000_000, y1: 1_000_000 } } else { b.extent };
        // keep the node count bounded
        loop {
            let nx = ((ext.x1 - ext.x0) / pitch + 3) as u64;
            let ny = ((ext.y1 - ext.y0) / pitch + 3) as u64;
            if nx * ny * nl as u64 <= MAX_NODES {
                break;
            }
            pitch = (pitch * 5 / 4) / 5_000 * 5_000 + 5_000;
        }
        // origin residues: most common pad-centre residue per axis (pads with a net)
        let mut hx: HashMap<i64, usize> = HashMap::new();
        let mut hy: HashMap<i64, usize> = HashMap::new();
        for pad in &b.pads {
            if pad.net == 0 {
                continue;
            }
            *hx.entry(pad.pos.x.rem_euclid(pitch)).or_insert(0) += 1;
            *hy.entry(pad.pos.y.rem_euclid(pitch)).or_insert(0) += 1;
        }
        let best = |h: &HashMap<i64, usize>| h.iter().max_by_key(|(r, c)| (**c, -**r)).map(|(r, _)| *r).unwrap_or(0);
        let ox = best(&hx);
        let oy = best(&hy);
        // one spare row/column on each side
        let x0 = ext.x0 - pitch;
        let y0 = ext.y0 - pitch;
        let origin = Pt::new(x0 - (x0 - ox).rem_euclid(pitch), y0 - (y0 - oy).rem_euclid(pitch));
        let nx = ((ext.x1 + pitch - origin.x) / pitch + 1).max(1) as u32;
        let ny = ((ext.y1 + pitch - origin.y) / pitch + 1).max(1) as u32;
        Lattice { origin, pitch, nx, ny, nl }
    }
}

/// Zero-filled atomic vectors without touching the memory (calloc-backed: pages are committed on
/// first write, so a cache over 24 M nodes that one net only visits locally stays small).
fn zeroed_u16(n: usize) -> Vec<AtomicU16> {
    let mut v = std::mem::ManuallyDrop::new(vec![0u16; n]);
    // SAFETY: AtomicU16 has the same size, alignment (2) and bit validity as u16.
    unsafe { Vec::from_raw_parts(v.as_mut_ptr() as *mut AtomicU16, v.len(), v.capacity()) }
}

fn zeroed_u8(n: usize) -> Vec<AtomicU8> {
    let mut v = std::mem::ManuallyDrop::new(vec![0u8; n]);
    // SAFETY: AtomicU8 has the same size, alignment and bit validity as u8.
    unsafe { Vec::from_raw_parts(v.as_mut_ptr() as *mut AtomicU8, v.len(), v.capacity()) }
}

/// Legal-move cache against static obstacles and rules: per node a `u16`,
/// low 8 bits = direction k computed, high 8 bits = direction k legal. Shared by threads (`&self`).
/// The cached value is meant to depend on (profile, node, k, net class) only, so that racing writers agree. It does not
/// at a free pad (and, without PCBR_DRCFIX, a GMASK aperture): the checker's exemption there reads routed copper (the
/// owner) and compares it with the asking net (check.rs `free_pad_owner`, `mask_exempt`), so S3's entry (MoveCache and
/// ViaCache alike) holds the verdict of the query that filled it (its net, the copper of its time), and racing writers
/// can differ (here legal wins, in ViaCache the last writer). A parent defect (H_EARLYFAIL_REVIEW_OPUS.md §2, 乙-1); the
/// PCBR_S3_EARLYFAIL probe and verify rerun read these caches without filling them (detail.rs `Orc::fill`).
#[derive(Debug, Default)]
pub struct MoveCache {
    bits: Vec<AtomicU16>,
}

impl MoveCache {
    pub fn new(n: usize) -> MoveCache {
        MoveCache { bits: zeroed_u16(n) }
    }
    pub fn is_allocated(&self) -> bool {
        !self.bits.is_empty()
    }
    #[inline]
    pub fn get(&self, node: u32, k: usize) -> Option<bool> {
        let b = self.bits[node as usize].load(Relaxed);
        if b & (1 << k) == 0 {
            None
        } else {
            Some(b & (1 << (k + 8)) != 0)
        }
    }
    /// Returns whether this call set the entry (direction k was not computed before): of racing writers exactly one
    /// gets true (S3's excess clock charges a shared fill to that thread).
    #[inline]
    pub fn set(&self, node: u32, k: usize, ok: bool) -> bool {
        let m = (1u16 << k) | if ok { 1u16 << (k + 8) } else { 0 };
        self.bits[node as usize].fetch_or(m, Relaxed) & (1 << k) == 0
    }
}

/// Via legality cache against statics: per (span slot, xy) 0 unknown, 1 legal, 2 illegal.
#[derive(Debug, Default)]
pub struct ViaCache {
    v: Vec<AtomicU8>,
    nxy: usize,
}

impl ViaCache {
    pub fn new(nslots: usize, nxy: usize) -> ViaCache {
        ViaCache { v: zeroed_u8(nslots * nxy), nxy }
    }
    pub fn is_allocated(&self) -> bool {
        !self.v.is_empty()
    }
    #[inline]
    pub fn get(&self, slot: usize, xy: u32) -> Option<bool> {
        match self.v[slot * self.nxy + xy as usize].load(Relaxed) {
            0 => None,
            1 => Some(true),
            _ => Some(false),
        }
    }
    /// Returns whether this call set the entry (it was unknown before): of racing writers exactly one gets true.
    #[inline]
    pub fn set(&self, slot: usize, xy: u32, ok: bool) -> bool {
        self.v[slot * self.nxy + xy as usize].swap(if ok { 1 } else { 2 }, Relaxed) == 0
    }
}

/// One bit per node (e.g. "no static obstacle within reach").
#[derive(Clone, Debug, Default)]
pub struct NodeBits {
    w: Vec<u64>,
}

impl NodeBits {
    pub fn new(n: usize) -> NodeBits {
        NodeBits { w: vec![0; n.div_ceil(64)] }
    }
    pub fn is_empty(&self) -> bool {
        self.w.is_empty()
    }
    #[inline]
    pub fn get(&self, i: u32) -> bool {
        let i = i as usize;
        self.w.get(i >> 6).map(|w| w & (1u64 << (i & 63)) != 0).unwrap_or(false)
    }
    #[inline]
    pub fn set(&mut self, i: u32, v: bool) {
        let i = i as usize;
        if v {
            self.w[i >> 6] |= 1u64 << (i & 63);
        } else {
            self.w[i >> 6] &= !(1u64 << (i & 63));
        }
    }
    pub fn count(&self) -> usize {
        self.w.iter().map(|w| w.count_ones() as usize).sum()
    }
    /// Set every bit that is set in `o` (same length).
    pub fn or_with(&mut self, o: &NodeBits) {
        for (a, b) in self.w.iter_mut().zip(&o.w) {
            *a |= *b;
        }
    }
}
