//! Packed R-tree (STR bulk load) over bounding boxes; static obstacles per layer (ARCH §1.4). Owner: B.
use crate::board::{Board, LayerId};
use crate::geom::BBox;

const FANOUT: usize = 16;

#[derive(Clone, Copy, Debug)]
struct Node {
    bb: BBox,
    start: u32,
    len: u32,
    leaf: bool,
}

/// Immutable packed R-tree of (bbox, id).
#[derive(Clone, Debug, Default)]
pub struct RTree {
    items: Vec<(BBox, u32)>,
    nodes: Vec<Node>,
    root: Option<usize>,
}

fn str_order<T, F: Fn(&T) -> BBox>(v: &mut [T], bbf: F) {
    let n = v.len();
    if n <= FANOUT {
        return;
    }
    let leaves = n.div_ceil(FANOUT);
    let slabs = (leaves as f64).sqrt().ceil() as usize;
    let per_slab = slabs * FANOUT;
    v.sort_by_key(|t| {
        let b = bbf(t);
        b.x0 / 2 + b.x1 / 2
    });
    for chunk in v.chunks_mut(per_slab) {
        chunk.sort_by_key(|t| {
            let b = bbf(t);
            b.y0 / 2 + b.y1 / 2
        });
    }
}

impl RTree {
    pub fn build(mut items: Vec<(BBox, u32)>) -> RTree {
        if items.is_empty() {
            return RTree::default();
        }
        str_order(&mut items, |t| t.0);
        let mut nodes: Vec<Node> = Vec::new();
        let mut cur: Vec<Node> = items
            .chunks(FANOUT)
            .enumerate()
            .map(|(i, ch)| {
                let mut bb = BBox::EMPTY;
                for (b, _) in ch {
                    bb = bb.union(b);
                }
                Node { bb, start: (i * FANOUT) as u32, len: ch.len() as u32, leaf: true }
            })
            .collect();
        while cur.len() > 1 {
            str_order(&mut cur, |n| n.bb);
            let base = nodes.len();
            nodes.extend_from_slice(&cur);
            cur = cur
                .chunks(FANOUT)
                .enumerate()
                .map(|(i, ch)| {
                    let mut bb = BBox::EMPTY;
                    for n in ch {
                        bb = bb.union(&n.bb);
                    }
                    Node { bb, start: (base + i * FANOUT) as u32, len: ch.len() as u32, leaf: false }
                })
                .collect();
        }
        let root = nodes.len();
        nodes.push(cur[0]);
        RTree { items, nodes, root: Some(root) }
    }

    /// Append the ids whose bbox overlaps q to `out` (no dedup needed: each id once per tree).
    pub fn query(&self, q: &BBox, out: &mut Vec<u32>) {
        let Some(root) = self.root else { return };
        if !self.nodes[root].bb.overlaps(q) {
            return;
        }
        // fixed stack holding only nodes that overlap q, pushed in the Vec version's order: the overlapping
        // nodes are expanded in the same sequence (the others had no effect there), so the ids come out in the
        // same order; at most height * (FANOUT - 1) + 1 entries
        const CAP: usize = 256;
        let mut st = [0u32; CAP];
        st[0] = root as u32;
        let mut sp = 1usize;
        while sp > 0 {
            sp -= 1;
            let n = &self.nodes[st[sp] as usize];
            let (s, e) = (n.start as usize, (n.start + n.len) as usize);
            if n.leaf {
                for (b, id) in &self.items[s..e] {
                    if b.overlaps(q) {
                        out.push(*id);
                    }
                }
            } else if sp + (e - s) <= CAP {
                for (c, ch) in self.nodes[s..e].iter().enumerate() {
                    if ch.bb.overlaps(q) {
                        st[sp] = (s + c) as u32;
                        sp += 1;
                    }
                }
            } else {
                // only for trees taller than 16 levels: continue in the Vec version, same order
                let mut stack: Vec<usize> = st[..sp].iter().map(|&x| x as usize).collect();
                stack.extend(s..e);
                self.query_vec(q, stack, out);
                return;
            }
        }
    }

    fn query_vec(&self, q: &BBox, mut stack: Vec<usize>, out: &mut Vec<u32>) {
        while let Some(ni) = stack.pop() {
            let n = self.nodes[ni];
            if !n.bb.overlaps(q) {
                continue;
            }
            let (s, e) = (n.start as usize, (n.start + n.len) as usize);
            if n.leaf {
                for (b, id) in &self.items[s..e] {
                    if b.overlaps(q) {
                        out.push(*id);
                    }
                }
            } else {
                stack.extend(s..e);
            }
        }
    }

    pub fn len(&self) -> usize {
        self.items.len()
    }
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }
}

/// Static obstacles of the board (Board::statics), one R-tree per copper layer, plus one over all of them.
#[derive(Clone, Debug, Default)]
pub struct StaticIndex {
    per_layer: Vec<RTree>,
    /// every static once (multi-layer queries: vias)
    all: RTree,
    /// layer set of each static (index = StaticId)
    layers: Vec<u64>,
}

impl StaticIndex {
    pub fn build(board: &Board) -> StaticIndex {
        let nl = board.layers.len();
        let mut lists: Vec<Vec<(BBox, u32)>> = vec![Vec::new(); nl];
        let mut all = Vec::with_capacity(board.statics.len());
        for (sid, s) in board.statics.iter().enumerate() {
            let bb = s.shape.bbox();
            for (l, list) in lists.iter_mut().enumerate() {
                if s.layers & (1u64 << l) != 0 {
                    list.push((bb, sid as u32));
                }
            }
            all.push((bb, sid as u32));
        }
        let layers = board.statics.iter().map(|s| s.layers).collect();
        StaticIndex { per_layer: lists.into_iter().map(RTree::build).collect(), all: RTree::build(all), layers }
    }

    /// Static ids on `layer` whose bbox overlaps q, appended to `out`.
    pub fn query(&self, layer: LayerId, q: &BBox, out: &mut Vec<u32>) {
        if let Some(t) = self.per_layer.get(layer as usize) {
            t.query(q, out);
        }
    }

    /// Static ids on any layer of `mask` (copper layers of the board) whose bbox overlaps q, appended to `out`
    /// in ascending order, each once: the same list as `query` on every layer of `mask`, then sort + dedup.
    pub fn query_layers(&self, mask: u64, q: &BBox, out: &mut Vec<u32>) {
        let nl = self.per_layer.len();
        let m = if nl >= 64 { mask } else { mask & ((1u64 << nl) - 1) };
        let s0 = out.len();
        self.all.query(q, out);
        let mut k = s0;
        for i in s0..out.len() {
            let id = out[i];
            if self.layers[id as usize] & m != 0 {
                out[k] = id;
                k += 1;
            }
        }
        out.truncate(k);
        out[s0..].sort_unstable();
    }
}
