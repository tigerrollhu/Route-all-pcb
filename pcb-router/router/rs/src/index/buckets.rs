//! Routed copper index: per layer a uniform bucket grid of item ids (ARCH §1.4).
//! Owner: C (v0 written by B to freeze the API; C may change the internals, not the pub API).
use crate::board::{LayerId, LayerSet, NetId};
use crate::geom::{BBox, Pt, Shape};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};

/// Diagnostic only (S3 sets it with PCBR_PROF): query_overlap_nets_tight adds the bucket entries it scanned and the
/// cells it read to IDX_SCANNED / IDX_CELLS.
pub static IDX_PROF: AtomicBool = AtomicBool::new(false);
pub static IDX_SCANNED: AtomicU64 = AtomicU64::new(0);
pub static IDX_CELLS: AtomicU64 = AtomicU64::new(0);

pub type ItemId = u32;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RoutedGeom {
    /// Track segment on one layer; r = half width.
    Seg { layer: LayerId, a: Pt, b: Pt },
    /// Via on span `span` (layers top..=bot); r = land radius, drill_r = drill radius.
    Via { span: u32, top: LayerId, bot: LayerId, p: Pt, drill_r: i64 },
}

/// One routed copper item with the clearances the checker resolved when it was added.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RoutedItem {
    pub net: NetId,
    pub cls: u32,
    pub geom: RoutedGeom,
    /// half width (segment) or land radius (via)
    pub r: i64,
    /// own copper clearance
    pub clr: i64,
    /// copper-to-hole clearance
    pub hclr: i64,
    /// hole-to-hole (vias only)
    pub h2h: i64,
    /// profile id it was routed with, -1 for foreign/human copper
    pub pid: i32,
    /// FORMAT.md routes flags ("-" or letters F, N, H)
    pub flags: String,
    /// width (segment) or diameter (via) as written to the routes file
    pub size: i64,
    /// drill (vias), 0 for segments
    pub drill: i64,
}

impl RoutedItem {
    pub fn layers(&self) -> LayerSet {
        match self.geom {
            RoutedGeom::Seg { layer, .. } => 1u64 << layer,
            RoutedGeom::Via { top, bot, .. } => {
                let mut m = 0u64;
                for l in top..=bot {
                    m |= 1u64 << l;
                }
                m
            }
        }
    }
    /// Copper shape (track capsule or via land).
    pub fn shape(&self) -> Shape {
        match self.geom {
            RoutedGeom::Seg { a, b, .. } => Shape::Capsule { a, b, r: self.r },
            RoutedGeom::Via { p, .. } => Shape::Circle { c: p, r: self.r },
        }
    }
    /// Drill shape (vias only).
    pub fn drill_shape(&self) -> Option<Shape> {
        match self.geom {
            RoutedGeom::Via { p, drill_r, .. } => Some(Shape::Circle { c: p, r: drill_r }),
            _ => None,
        }
    }
    pub fn bbox(&self) -> BBox {
        self.shape().bbox()
    }
}

/// One bucket entry: the item id with its bbox (i32: |coords| <= COORD_LIMIT = 2^30), so that box
/// prefilters run over the contiguous bucket without touching the items.
#[derive(Clone, Copy, Debug)]
struct Entry {
    id: ItemId,
    net: NetId,
    x0: i32,
    y0: i32,
    x1: i32,
    y1: i32,
    /// the item's largest own distance rule: max(clr, hclr, h2h) (query_overlap_nets_tight)
    c: i32,
}

/// Uniform bucket grid per layer over the board bbox.
#[derive(Clone, Debug)]
pub struct RoutedIndex {
    origin: Pt,
    side: i64,
    nx: usize,
    ny: usize,
    nl: usize,
    cells: Vec<Vec<Entry>>,
    items: Vec<Option<RoutedItem>>,
    free: Vec<ItemId>,
    /// the board's largest pair clearance (0 = none; set_pc_max), for the asking side of query_overlap_nets_tight
    pc_max: i64,
    /// the largest entry c inserted so far (query_tight2's cell range)
    cmax: i32,
    /// the largest drill radius beyond its land radius of the vias inserted so far (query_bb; 0 for real vias)
    dex: i64,
}

impl RoutedIndex {
    /// `bb` = board extent, `side` = bucket side in nm (ARCH: 0.5 mm or 4x the largest inflation).
    pub fn new(bb: BBox, nlayers: usize, side: i64) -> RoutedIndex {
        let side = side.max(1000);
        let bb = if bb.is_empty() { BBox { x0: 0, y0: 0, x1: side, y1: side } } else { bb };
        let nx = (((bb.x1 - bb.x0) / side) + 1).clamp(1, 1 << 14) as usize;
        let ny = (((bb.y1 - bb.y0) / side) + 1).clamp(1, 1 << 14) as usize;
        RoutedIndex {
            origin: Pt::new(bb.x0, bb.y0),
            side,
            nx,
            ny,
            nl: nlayers,
            cells: vec![Vec::new(); nx * ny * nlayers.max(1)],
            items: Vec::new(),
            free: Vec::new(),
            pc_max: 0,
            cmax: 0,
            dex: 0,
        }
    }

    /// PCBR_CHKBB (checker path): `query(layer, q, out)` less the ids whose own bbox (grown by the largest drill excess,
    /// see `dex`) misses q, APPENDED to `out` in ascending id order, each once; returns the number of ids `query` would
    /// have given (callers keep their unit counts). Same candidates for every caller whose q already holds the reach of
    /// all its tests (the checker's q = shape bbox + max_clr + 1 [+ aperture reach]): an item whose bbox misses q is
    /// farther than any of them, so the conflicts are the same, in the same order.
    pub fn query_bb(&self, layer: LayerId, q: &BBox, out: &mut Vec<ItemId>) -> u64 {
        if (layer as usize) >= self.nl {
            return 0;
        }
        let (x0, y0, x1, y1) = self.cell_range(q);
        let l = layer as usize;
        let c32 = |v: i64| v.clamp(i32::MIN as i64, i32::MAX as i64) as i32;
        let g = q.inflate(self.dex);
        let (qx0, qy0, qx1, qy1) = (c32(g.x0), c32(g.y0), c32(g.x1), c32(g.y1));
        let cx = |v: i32| (((v as i64 - self.origin.x).max(0) / self.side) as usize).min(self.nx - 1);
        let cy = |v: i32| (((v as i64 - self.origin.y).max(0) / self.side) as usize).min(self.ny - 1);
        let start = out.len();
        let mut n = 0u64;
        for y in y0..=y1 {
            let row = (l * self.ny + y) * self.nx;
            for x in x0..=x1 {
                for e in &self.cells[row + x] {
                    // once per id: in the range's cell holding the low corner of the item's own cells
                    if cx(e.x0).max(x0) != x || cy(e.y0).max(y0) != y {
                        continue;
                    }
                    n += 1;
                    if e.x0 <= qx1 && qx0 <= e.x1 && e.y0 <= qy1 && qy0 <= e.y1 {
                        out.push(e.id);
                    }
                }
            }
        }
        out[start..].sort_unstable();
        n
    }

    /// The board's largest pair clearance (Checker::new).
    pub fn set_pc_max(&mut self, v: i64) {
        self.pc_max = v.max(0);
    }

    pub fn pc_max(&self) -> i64 {
        self.pc_max
    }

    /// Bucket side (nm).
    pub fn side(&self) -> i64 {
        self.side
    }

    /// The same items (same ids, same free list) in buckets of a new side (PCBR_S3_TIGHTQ=2, S3 only): the cells are
    /// built again with every live item in id order, so bucket order changes (callers that read query_overlap* order
    /// must not depend on it; query() sorts).
    pub fn reside(&mut self, side: i64) {
        let side = side.max(1000);
        let x1 = self.origin.x + self.side * self.nx as i64;
        let y1 = self.origin.y + self.side * self.ny as i64;
        self.side = side;
        self.nx = (((x1 - self.origin.x) / side) + 1).clamp(1, 1 << 14) as usize;
        self.ny = (((y1 - self.origin.y) / side) + 1).clamp(1, 1 << 14) as usize;
        self.cells = vec![Vec::new(); self.nx * self.ny * self.nl.max(1)];
        for id in 0..self.items.len() {
            let Some(it) = self.items[id].as_ref() else { continue };
            let bb = it.bbox();
            let lm = it.layers();
            let c = it.clr.max(it.hclr).max(it.h2h).clamp(0, i32::MAX as i64) as i32;
            let e = Entry { id: id as ItemId, net: it.net, x0: bb.x0 as i32, y0: bb.y0 as i32, x1: bb.x1 as i32, y1: bb.y1 as i32, c };
            let (cx0, cy0, cx1, cy1) = self.cell_range(&bb);
            for l in 0..self.nl {
                if lm & (1u64 << l) == 0 {
                    continue;
                }
                for y in cy0..=cy1 {
                    for x in cx0..=cx1 {
                        self.cells[(l * self.ny + y) * self.nx + x].push(e);
                    }
                }
            }
        }
    }

    /// The largest own rule c of the items inserted so far (never lowered).
    pub fn cmax(&self) -> i64 {
        self.cmax as i64
    }

    /// PCBR_S3_TIGHTQ=2: the entries within max(own, their c) + 1 of `core`, reading only the cells of core grown by
    /// max(own, cmax) + 1 (unordered: callers sort); `scanned` += the entries whose bbox met that box.
    #[allow(clippy::too_many_arguments)]
    pub fn query_tight2(&self, layer: LayerId, core: &BBox, own: i64, keep: impl Fn(NetId) -> bool, out: &mut Vec<ItemId>, scanned: &mut u64) {
        if (layer as usize) >= self.nl {
            return;
        }
        let own = own.max(0);
        let q = core.inflate(own.max(self.cmax as i64) + 1);
        let (x0, y0, x1, y1) = self.cell_range(&q);
        let l = layer as usize;
        let c32 = |v: i64| v.clamp(i32::MIN as i64, i32::MAX as i64) as i32;
        let (qx0, qy0, qx1, qy1) = (c32(q.x0), c32(q.y0), c32(q.x1), c32(q.y1));
        let (cx0, cy0, cx1, cy1) = (core.x0, core.y0, core.x1, core.y1);
        let cx = |v: i32| (((v as i64 - self.origin.x).max(0) / self.side) as usize).min(self.nx - 1);
        let cy = |v: i32| (((v as i64 - self.origin.y).max(0) / self.side) as usize).min(self.ny - 1);
        for y in y0..=y1 {
            let row = (l * self.ny + y) * self.nx;
            for x in x0..=x1 {
                for e in &self.cells[row + x] {
                    if e.x0 <= qx1 && qx0 <= e.x1 && e.y0 <= qy1 && qy0 <= e.y1 {
                        if cx(e.x0.max(qx0)) != x || cy(e.y0.max(qy0)) != y {
                            continue;
                        }
                        if !keep(e.net) {
                            continue;
                        }
                        *scanned += 1;
                        let r = own.max(e.c as i64) + 1;
                        if e.x0 as i64 - r > cx1 || cx0 > e.x1 as i64 + r || e.y0 as i64 - r > cy1 || cy0 > e.y1 as i64 + r {
                            continue;
                        }
                        out.push(e.id);
                    }
                }
            }
        }
    }

    fn cell_range(&self, q: &BBox) -> (usize, usize, usize, usize) {
        let cx = |x: i64| (((x - self.origin.x).max(0) / self.side) as usize).min(self.nx - 1);
        let cy = |y: i64| (((y - self.origin.y).max(0) / self.side) as usize).min(self.ny - 1);
        (cx(q.x0), cy(q.y0), cx(q.x1), cy(q.y1))
    }

    pub fn insert(&mut self, item: RoutedItem) -> ItemId {
        let bb = item.bbox();
        let lm = item.layers();
        let id = match self.free.pop() {
            Some(id) => {
                self.items[id as usize] = Some(item);
                id
            }
            None => {
                self.items.push(Some(item));
                (self.items.len() - 1) as ItemId
            }
        };
        let (x0, y0, x1, y1) = self.cell_range(&bb);
        let (net, c) = self.items[id as usize].as_ref().map(|it| (it.net, it.clr.max(it.hclr).max(it.h2h).clamp(0, i32::MAX as i64) as i32)).unwrap_or((0, 0));
        self.cmax = self.cmax.max(c);
        if let Some(RoutedItem { geom: RoutedGeom::Via { drill_r, .. }, r, .. }) = self.items[id as usize].as_ref() {
            self.dex = self.dex.max(drill_r - r);
        }
        let e = Entry { id, net, x0: bb.x0 as i32, y0: bb.y0 as i32, x1: bb.x1 as i32, y1: bb.y1 as i32, c };
        for l in 0..self.nl {
            if lm & (1u64 << l) == 0 {
                continue;
            }
            for y in y0..=y1 {
                for x in x0..=x1 {
                    self.cells[(l * self.ny + y) * self.nx + x].push(e);
                }
            }
        }
        id
    }

    pub fn remove(&mut self, id: ItemId) -> Option<RoutedItem> {
        let item = self.items.get_mut(id as usize)?.take()?;
        let bb = item.bbox();
        let lm = item.layers();
        let (x0, y0, x1, y1) = self.cell_range(&bb);
        for l in 0..self.nl {
            if lm & (1u64 << l) == 0 {
                continue;
            }
            for y in y0..=y1 {
                for x in x0..=x1 {
                    self.cells[(l * self.ny + y) * self.nx + x].retain(|e| e.id != id);
                }
            }
        }
        self.free.push(id);
        Some(item)
    }

    pub fn get(&self, id: ItemId) -> Option<&RoutedItem> {
        self.items.get(id as usize).and_then(|o| o.as_ref())
    }

    /// Clears `out`, then fills it with the ids of items on `layer` whose bucket overlaps q (sorted, unique).
    /// Callers still run the exact test; this is only a candidate set.
    pub fn query(&self, layer: LayerId, q: &BBox, out: &mut Vec<ItemId>) {
        out.clear();
        if (layer as usize) >= self.nl {
            return;
        }
        let (x0, y0, x1, y1) = self.cell_range(q);
        let l = layer as usize;
        for y in y0..=y1 {
            for x in x0..=x1 {
                out.extend(self.cells[(l * self.ny + y) * self.nx + x].iter().map(|e| e.id));
            }
        }
        out.sort_unstable();
        out.dedup();
    }

    /// Like `query` but appends to `out` without sorting or deduplication (an item spanning several
    /// buckets appears once per bucket). For hot loops that dedup themselves.
    pub fn query_raw(&self, layer: LayerId, q: &BBox, out: &mut Vec<ItemId>) {
        if (layer as usize) >= self.nl {
            return;
        }
        let (x0, y0, x1, y1) = self.cell_range(q);
        let l = layer as usize;
        for y in y0..=y1 {
            let row = (l * self.ny + y) * self.nx;
            for x in x0..=x1 {
                out.extend(self.cells[row + x].iter().map(|e| e.id));
            }
        }
    }

    /// Like `query_raw` but appends only the ids whose own bbox overlaps q, each once (the box test
    /// runs on the bucket entries, the items are not touched).
    pub fn query_overlap(&self, layer: LayerId, q: &BBox, out: &mut Vec<ItemId>) {
        self.query_overlap_nets(layer, q, |_| true, out)
    }

    /// `query_overlap` restricted to items whose net passes `keep`.
    pub fn query_overlap_nets(&self, layer: LayerId, q: &BBox, keep: impl Fn(NetId) -> bool, out: &mut Vec<ItemId>) {
        if (layer as usize) >= self.nl {
            return;
        }
        let (x0, y0, x1, y1) = self.cell_range(q);
        let l = layer as usize;
        let c32 = |v: i64| v.clamp(i32::MIN as i64, i32::MAX as i64) as i32;
        let (qx0, qy0, qx1, qy1) = (c32(q.x0), c32(q.y0), c32(q.x1), c32(q.y1));
        let cx = |v: i32| (((v as i64 - self.origin.x).max(0) / self.side) as usize).min(self.nx - 1);
        let cy = |v: i32| (((v as i64 - self.origin.y).max(0) / self.side) as usize).min(self.ny - 1);
        for y in y0..=y1 {
            let row = (l * self.ny + y) * self.nx;
            for x in x0..=x1 {
                for e in &self.cells[row + x] {
                    if e.x0 <= qx1 && qx0 <= e.x1 && e.y0 <= qy1 && qy0 <= e.y1 {
                        // report once: in the bucket holding the low corner of (item bbox ∩ q)
                        if cx(e.x0.max(qx0)) != x || cy(e.y0.max(qy0)) != y {
                            continue;
                        }
                        if keep(e.net) {
                            out.push(e.id);
                        }
                    }
                }
            }
        }
    }

    /// `query_overlap_nets(layer, q, keep, out)` less the entries that cannot come within reach of `core`: an entry is
    /// reported only when its bbox grown by max(own, its own rule c) + 1 overlaps `core` (the asking shape's bbox).
    /// Conservative for every test whose distance is at most max(own, c) between shapes inside the two bboxes. Same
    /// cells, same order, same report-once rule as query_overlap_nets: the ids are a subsequence of its output.
    /// `loose` += the number of ids query_overlap_nets would have reported (callers keep their work counters as before).
    #[allow(clippy::too_many_arguments)]
    pub fn query_overlap_nets_tight(&self, layer: LayerId, q: &BBox, core: &BBox, own: i64, keep: impl Fn(NetId) -> bool, out: &mut Vec<ItemId>, loose: &mut u64) {
        if (layer as usize) >= self.nl {
            return;
        }
        let (x0, y0, x1, y1) = self.cell_range(q);
        let l = layer as usize;
        let c32 = |v: i64| v.clamp(i32::MIN as i64, i32::MAX as i64) as i32;
        let (qx0, qy0, qx1, qy1) = (c32(q.x0), c32(q.y0), c32(q.x1), c32(q.y1));
        let (cx0, cy0, cx1, cy1) = (core.x0, core.y0, core.x1, core.y1);
        let own = own.max(0);
        let cx = |v: i32| (((v as i64 - self.origin.x).max(0) / self.side) as usize).min(self.nx - 1);
        let cy = |v: i32| (((v as i64 - self.origin.y).max(0) / self.side) as usize).min(self.ny - 1);
        if IDX_PROF.load(Relaxed) {
            let mut ns = 0u64;
            for y in y0..=y1 {
                let row = (l * self.ny + y) * self.nx;
                for x in x0..=x1 {
                    ns += self.cells[row + x].len() as u64;
                }
            }
            IDX_SCANNED.fetch_add(ns, Relaxed);
            IDX_CELLS.fetch_add(((y1 - y0 + 1) * (x1 - x0 + 1)) as u64, Relaxed);
        }
        for y in y0..=y1 {
            let row = (l * self.ny + y) * self.nx;
            for x in x0..=x1 {
                for e in &self.cells[row + x] {
                    if e.x0 <= qx1 && qx0 <= e.x1 && e.y0 <= qy1 && qy0 <= e.y1 {
                        // report once: in the bucket holding the low corner of (item bbox ∩ q)
                        if cx(e.x0.max(qx0)) != x || cy(e.y0.max(qy0)) != y {
                            continue;
                        }
                        if !keep(e.net) {
                            continue;
                        }
                        *loose += 1;
                        let r = own.max(e.c as i64) + 1;
                        if e.x0 as i64 - r > cx1 || cx0 > e.x1 as i64 + r || e.y0 as i64 - r > cy1 || cy0 > e.y1 as i64 + r {
                            continue;
                        }
                        out.push(e.id);
                    }
                }
            }
        }
    }

    /// Upper bound (exclusive) of the item ids in use.
    pub fn id_bound(&self) -> usize {
        self.items.len()
    }

    pub fn iter(&self) -> impl Iterator<Item = (ItemId, &RoutedItem)> {
        self.items.iter().enumerate().filter_map(|(i, o)| o.as_ref().map(|it| (i as ItemId, it)))
    }

    pub fn len(&self) -> usize {
        self.items.iter().filter(|o| o.is_some()).count()
    }
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}
