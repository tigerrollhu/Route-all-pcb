//! Polygons: rings, containment, convexity, orientation. All exact.
use super::prim::{BBox, Pt};

/// Polygon with holes: rings[0] outer boundary, rings[1..] holes. No repeated closing vertex.
#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct PolyH {
    pub rings: Vec<Vec<Pt>>,
}

#[inline]
pub fn orient(a: Pt, b: Pt, c: Pt) -> i128 {
    (b.x - a.x) as i128 * (c.y - a.y) as i128 - (b.y - a.y) as i128 * (c.x - a.x) as i128
}

/// p lies on the closed segment ab.
#[inline]
pub fn on_segment(a: Pt, b: Pt, p: Pt) -> bool {
    orient(a, b, p) == 0
        && p.x >= a.x.min(b.x)
        && p.x <= a.x.max(b.x)
        && p.y >= a.y.min(b.y)
        && p.y <= a.y.max(b.y)
}

/// Twice the signed area (positive = CCW in a y-up frame; KiCad's y-down frame flips the visual sense,
/// the kernel only needs consistency).
pub fn area2(ring: &[Pt]) -> i128 {
    let n = ring.len();
    let mut s: i128 = 0;
    for i in 0..n {
        let a = ring[i];
        let b = ring[(i + 1) % n];
        s += a.x as i128 * b.y as i128 - b.x as i128 * a.y as i128;
    }
    s
}

/// Reorder a ring to positive orientation (area2 > 0).
pub fn make_ccw(ring: &mut [Pt]) {
    if area2(ring) < 0 {
        ring.reverse();
    }
}

/// True iff the ring (already positive orientation) is convex (collinear vertices allowed).
pub fn is_convex_ccw(ring: &[Pt]) -> bool {
    let n = ring.len();
    if n < 3 {
        return false;
    }
    for i in 0..n {
        if orient(ring[i], ring[(i + 1) % n], ring[(i + 2) % n]) < 0 {
            return false;
        }
    }
    area2(ring) > 0
}

/// Point in a single ring (even-odd), boundary counts as inside.
pub fn ring_contains(ring: &[Pt], p: Pt) -> bool {
    let Some(&last) = ring.last() else { return false };
    let mut inside = false;
    // edges (last, 0), (0, 1), ...: the parity and the on-boundary exit do not depend on the edge order
    let mut a = last;
    for &b in ring {
        if on_segment(a, b, p) {
            return true;
        }
        if (a.y > p.y) != (b.y > p.y) {
            let lhs = (p.x - a.x) as i128 * (b.y - a.y) as i128;
            let rhs = (p.y - a.y) as i128 * (b.x - a.x) as i128;
            let crosses = if b.y > a.y { lhs < rhs } else { lhs > rhs };
            if crosses {
                inside = !inside;
            }
        }
        a = b;
    }
    inside
}

/// Point inside a convex positive-oriented ring, boundary inclusive.
#[inline]
pub fn convex_contains(ring: &[Pt], p: Pt) -> bool {
    let Some(&last) = ring.last() else { return true };
    // edges (last, 0), (0, 1), ... (no modulo); a conjunction, so the order does not change the answer
    let mut a = last;
    for &b in ring {
        if orient(a, b, p) < 0 {
            return false;
        }
        a = b;
    }
    true
}

impl PolyH {
    pub fn new(rings: Vec<Vec<Pt>>) -> PolyH {
        PolyH { rings }
    }
    pub fn bbox(&self) -> BBox {
        let mut b = BBox::EMPTY;
        for r in &self.rings {
            for p in r {
                b.add_pt(*p);
            }
        }
        b
    }
    /// Material test, boundary inclusive: inside the outer ring and not strictly inside a hole.
    pub fn contains(&self, p: Pt) -> bool {
        if self.rings.is_empty() || !ring_contains(&self.rings[0], p) {
            return false;
        }
        for h in &self.rings[1..] {
            if ring_contains(h, p) {
                // on a hole boundary still counts as material
                let n = h.len();
                let on_b = (0..n).any(|i| on_segment(h[i], h[(i + 1) % n], p));
                if !on_b {
                    return false;
                }
            }
        }
        true
    }
    /// Iterate all boundary edges (outer and holes).
    pub fn edges(&self) -> impl Iterator<Item = (Pt, Pt)> + '_ {
        // (r[i], r[i + 1 mod n]) in order of i, without the modulo
        self.rings.iter().flat_map(|r| r.iter().copied().zip(r.iter().skip(1).chain(r.first()).copied()))
    }
    pub fn normalize(&mut self) {
        for (i, r) in self.rings.iter_mut().enumerate() {
            make_ccw(r);
            if i > 0 {
                r.reverse();
            }
        }
    }
}
