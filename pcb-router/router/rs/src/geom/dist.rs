//! Exact distance comparisons between cores. `core_cmp(A, B, t, strict)` decides
//! dist(A, B) >= t (or > t when strict). Every decision is exact (i128 predicates, no division, no floats);
//! box-gap accepts are exact lower bounds.
use super::poly::{convex_contains, on_segment, orient, PolyH};
use super::prim::{Pt, Shape};

#[derive(Clone, Copy, Debug)]
pub enum Core<'a> {
    Point(Pt),
    Seg(Pt, Pt),
    Convex(&'a [Pt]),
    General(&'a PolyH),
}

impl Shape {
    pub fn core(&self) -> Core<'_> {
        match self {
            Shape::Circle { c, .. } => Core::Point(*c),
            Shape::Capsule { a, b, .. } => Core::Seg(*a, *b),
            Shape::Poly { pts, .. } => Core::Convex(pts),
            Shape::General { poly, .. } => Core::General(poly),
        }
    }
}

#[inline]
fn sq(v: i128) -> i128 {
    v * v
}

#[inline]
fn cmp(lhs: i128, rhs: i128, strict: bool) -> bool {
    if strict {
        lhs > rhs
    } else {
        lhs >= rhs
    }
}

/// dist(p, q) >= t  (> t if strict), t >= 0.
#[inline]
pub fn pt_pt(p: Pt, q: Pt, t: i64, strict: bool) -> bool {
    let d2 = sq((p.x - q.x) as i128) + sq((p.y - q.y) as i128);
    cmp(d2, sq(t as i128), strict)
}

/// dist(p, segment ab) >= t (> t if strict), t >= 0. Exact in i128 (measured faster than a floating filter).
#[inline]
pub fn pt_seg(p: Pt, a: Pt, b: Pt, t: i64, strict: bool) -> bool {
    let dx = (b.x - a.x) as i128;
    let dy = (b.y - a.y) as i128;
    let vx = (p.x - a.x) as i128;
    let vy = (p.y - a.y) as i128;
    let dot = vx * dx + vy * dy;
    let t2 = sq(t as i128);
    if dot <= 0 {
        return cmp(sq(vx) + sq(vy), t2, strict);
    }
    let len2 = sq(dx) + sq(dy);
    if dot >= len2 {
        let wx = (p.x - b.x) as i128;
        let wy = (p.y - b.y) as i128;
        return cmp(sq(wx) + sq(wy), t2, strict);
    }
    let cr = dx * vy - dy * vx;
    cmp(sq(cr), t2 * len2, strict)
}

/// Closed segments ab and cd share a point.
#[inline]
pub fn seg_intersect(a: Pt, b: Pt, c: Pt, d: Pt) -> bool {
    // closed boxes apart: no shared point
    if a.x.max(b.x) < c.x.min(d.x) || c.x.max(d.x) < a.x.min(b.x) || a.y.max(b.y) < c.y.min(d.y) || c.y.max(d.y) < a.y.min(b.y) {
        return false;
    }
    seg_intersect_exact(a, b, c, d)
}

/// `seg_intersect` without the box test (i128 orientations).
fn seg_intersect_exact(a: Pt, b: Pt, c: Pt, d: Pt) -> bool {
    let o1 = orient(a, b, c).signum();
    let o2 = orient(a, b, d).signum();
    let o3 = orient(c, d, a).signum();
    let o4 = orient(c, d, b).signum();
    if o1 * o2 < 0 && o3 * o4 < 0 {
        return true;
    }
    (o1 == 0 && on_segment(a, b, c))
        || (o2 == 0 && on_segment(a, b, d))
        || (o3 == 0 && on_segment(c, d, a))
        || (o4 == 0 && on_segment(c, d, b))
}

/// Gap between the closed intervals [a0, a1] and [b0, b1] (0 when they meet).
#[inline]
fn gap(a0: i64, a1: i64, b0: i64, b1: i64) -> i64 {
    (b0 - a1).max(a0 - b1).max(0)
}

/// Boxes with axis gaps gx, gy >= 0, not both 0: disjoint, and every point pair is at least sqrt(gx^2 + gy^2)
/// apart, so that bound >= t (> t) makes dist >= t (> t) certain.
#[inline]
fn boxes_apart(gx: i64, gy: i64, t: i64, strict: bool) -> bool {
    (gx > 0 || gy > 0) && t >= 0 && cmp(sq(gx as i128) + sq(gy as i128), sq(t as i128), strict)
}

/// dist(segment ab, segment cd) >= t (> t if strict).
/// The segments are clear iff all four endpoint-to-segment distances clear t and they do not meet; the endpoint
/// tests come first (they exit early on a conflict), the crossing test only when the boxes touch.
#[inline]
pub fn seg_seg(a: Pt, b: Pt, c: Pt, d: Pt, t: i64, strict: bool) -> bool {
    let gx = gap(a.x.min(b.x), a.x.max(b.x), c.x.min(d.x), c.x.max(d.x));
    let gy = gap(a.y.min(b.y), a.y.max(b.y), c.y.min(d.y), c.y.max(d.y));
    if boxes_apart(gx, gy, t, strict) {
        return true;
    }
    if !(pt_seg(a, c, d, t, strict) && pt_seg(b, c, d, t, strict) && pt_seg(c, a, b, t, strict) && pt_seg(d, a, b, t, strict)) {
        return false;
    }
    gx > 0 || gy > 0 || !seg_intersect_exact(a, b, c, d)
}

fn area_contains(area: &Core, p: Pt) -> bool {
    match area {
        Core::Convex(r) => convex_contains(r, p),
        Core::General(g) => g.contains(p),
        _ => false,
    }
}

fn area_edges<'a>(area: &'a Core<'a>) -> Box<dyn Iterator<Item = (Pt, Pt)> + 'a> {
    match area {
        Core::Convex(r) => {
            let n = r.len();
            Box::new((0..n).map(move |i| (r[i], r[(i + 1) % n])))
        }
        Core::General(g) => Box::new(g.edges()),
        _ => Box::new(std::iter::empty()),
    }
}

/// One witness point per ring (first vertex), for overlap-by-containment tests.
fn ring_witnesses(area: &Core) -> Vec<Pt> {
    match area {
        Core::Convex(r) => vec![r[0]],
        Core::General(g) => g.rings.iter().map(|r| r[0]).collect(),
        _ => vec![],
    }
}

/// Segment (or point when a == b) against an area.
fn seg_area(a: Pt, b: Pt, area: &Core, t: i64, strict: bool) -> bool {
    match area {
        Core::Convex(r) => {
            // box of the polygon apart from the segment's box: neither contains a point of the other
            let (mut x0, mut y0, mut x1, mut y1) = (i64::MAX, i64::MAX, i64::MIN, i64::MIN);
            for q in r.iter() {
                x0 = x0.min(q.x);
                y0 = y0.min(q.y);
                x1 = x1.max(q.x);
                y1 = y1.max(q.y);
            }
            let gx = gap(a.x.min(b.x), a.x.max(b.x), x0, x1);
            let gy = gap(a.y.min(b.y), a.y.max(b.y), y0, y1);
            if boxes_apart(gx, gy, t, strict) {
                return true;
            }
            if convex_contains(r, a) || convex_contains(r, b) {
                return false;
            }
            // edges (last, 0), (0, 1), ... (no modulo); a conjunction, so the order does not change the answer
            let Some(&last) = r.last() else { return true };
            let mut p = last;
            for &q in r.iter() {
                if !seg_seg(a, b, p, q, t, strict) {
                    return false;
                }
                p = q;
            }
            true
        }
        Core::General(g) => {
            if g.contains(a) || g.contains(b) {
                return false;
            }
            for (p, q) in g.edges() {
                if !seg_seg(a, b, p, q, t, strict) {
                    return false;
                }
            }
            true
        }
        _ => true,
    }
}

/// dist(A, B) >= t (> t if strict). Negative t is always satisfied; t == 0 non-strict too.
pub fn core_cmp(a: &Core, b: &Core, t: i64, strict: bool) -> bool {
    if t < 0 || (t == 0 && !strict) {
        return true;
    }
    use Core::*;
    match (a, b) {
        (Point(p), Point(q)) => pt_pt(*p, *q, t, strict),
        (Point(p), Seg(c, d)) | (Seg(c, d), Point(p)) => pt_seg(*p, *c, *d, t, strict),
        (Seg(p, q), Seg(c, d)) => seg_seg(*p, *q, *c, *d, t, strict),
        (Point(p), ar) | (ar, Point(p)) => seg_area(*p, *p, ar, t, strict),
        (Seg(p, q), ar) | (ar, Seg(p, q)) => seg_area(*p, *q, ar, t, strict),
        (x, y) => {
            for w in ring_witnesses(x) {
                if area_contains(y, w) {
                    return false;
                }
            }
            for w in ring_witnesses(y) {
                if area_contains(x, w) {
                    return false;
                }
            }
            for (p, q) in area_edges(x) {
                for (c, d) in area_edges(y) {
                    if !seg_seg(p, q, c, d, t, strict) {
                        return false;
                    }
                }
            }
            true
        }
    }
}

/// dist(coreA, coreB) >= t.
#[inline]
pub fn core_ge(a: &Core, b: &Core, t: i64) -> bool {
    core_cmp(a, b, t, false)
}

/// Clearance test between two shapes: dist >= clr + rA + rB (the legality relation of ARCH §1.2).
#[inline]
pub fn shape_ge(a: &Shape, b: &Shape, clr: i64) -> bool {
    core_cmp(&a.core(), &b.core(), clr + a.radius() + b.radius(), false)
}

/// The two shapes share a point (dist <= rA + rB).
#[inline]
pub fn shapes_touch(a: &Shape, b: &Shape) -> bool {
    !core_cmp(&a.core(), &b.core(), a.radius() + b.radius(), true)
}

/// Pad copper joins another pad's without a track only when the two overlap by more than this (nm).
pub const PAD_JOIN_MIN: i64 = 1000;

/// Two convex polygons overlap by more than `depth` nm on every separating axis (their edge normals), in i128:
/// the overlap o on an axis with integer normal n (|n|^2 = nn) exceeds depth iff o > 0 and o^2 > depth^2 * nn.
fn convex_overlap_gt(a: &[Pt], b: &[Pt], depth: i64) -> bool {
    for poly in [a, b] {
        let n = poly.len();
        for i in 0..n {
            let (p, q) = (poly[i], poly[(i + 1) % n]);
            let (nx, ny) = (-((q.y - p.y) as i128), (q.x - p.x) as i128);
            let nn = nx * nx + ny * ny;
            if nn == 0 {
                continue;
            }
            let proj = |s: &[Pt]| s.iter().fold((i128::MAX, i128::MIN), |(lo, hi), v| {
                let d = v.x as i128 * nx + v.y as i128 * ny;
                (lo.min(d), hi.max(d))
            });
            let ((a0, a1), (b0, b1)) = (proj(a), proj(b));
            let o = a1.min(b1) - a0.max(b0);
            if o <= 0 || o * o <= (depth as i128) * (depth as i128) * nn {
                return false;
            }
        }
    }
    !a.is_empty() && !b.is_empty()
}

/// Two pads' copper (on a common connection layer, `Pad::conn_layers`) is joined as KiCad's connectivity joins it,
/// without a track: the shapes overlap by more than PAD_JOIN_MIN. Tangent pads (distance exactly 0) are two
/// groups, though `shapes_touch` holds for them. Rounded shapes by core distance; two sharp convex polygons by
/// separating axes (their core distance is 0 for both overlap and tangency); other sharp shapes by contact.
/// KiCad cases (D, PW-679): 0407 P3.1 / P5.1 (+3V3, two 1.9 mm round pins 1.9 mm apart), 0643 R5.1 / REF**_51.1
/// (GND, rect edge on the r 0.3 mm pad's circle), 0674 IC pads / via-footprint pads; all unconnected in KiCad.
pub fn pads_joined(a: &Shape, b: &Shape) -> bool {
    if a.radius() + b.radius() > PAD_JOIN_MIN {
        return !shape_ge(a, b, -PAD_JOIN_MIN);
    }
    match (a, b) {
        (Shape::Poly { pts: pa, .. }, Shape::Poly { pts: pb, .. }) => convex_overlap_gt(pa, pb, PAD_JOIN_MIN),
        _ => shapes_touch(a, b),
    }
}

/// The shape lies inside the polygon (every core point inside and the grown shape off the boundary).
pub fn enclosed_in(s: &Shape, poly: &PolyH) -> bool {
    for p in s.core_points() {
        if !poly.contains(p) {
            return false;
        }
    }
    let r = s.radius();
    let core = s.core();
    for (p, q) in poly.edges() {
        if !core_cmp(&core, &Core::Seg(p, q), r, false) {
            return false;
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cap(ax: i64, ay: i64, bx: i64, by: i64, r: i64) -> Shape {
        Shape::Capsule { a: Pt::new(ax, ay), b: Pt::new(bx, by), r }
    }

    #[test]
    fn zero_slack_gate_is_exact() {
        // OSM-L U2 case of ARCH §0: balls 0.254 at pitch 0.5, track 0.082, clearance 0.082 -> zero slack.
        let ball_a = Shape::Circle { c: Pt::new(0, 0), r: 127_000 };
        let ball_b = Shape::Circle { c: Pt::new(500_000, 0), r: 127_000 };
        let track = cap(250_000, -1_000_000, 250_000, 1_000_000, 41_000);
        assert!(shape_ge(&track, &ball_a, 82_000));
        assert!(shape_ge(&track, &ball_b, 82_000));
        // one nm off centre fails on one side
        let off = cap(250_001, -1_000_000, 250_001, 1_000_000, 41_000);
        assert!(!shape_ge(&off, &ball_b, 82_000));
    }

    #[test]
    fn diagonal_and_polygon() {
        // 45-degree track vs square pad: distance from (0,0)-(1000,1000) to square [2000,3000]^2 is |(2000,2000)-(1000,1000)| = 1414.2
        let pad = Shape::Poly { pts: vec![Pt::new(2000, 2000), Pt::new(3000, 2000), Pt::new(3000, 3000), Pt::new(2000, 3000)], r: 0 };
        let t = cap(0, 0, 1000, 1000, 0);
        assert!(shape_ge(&t, &pad, 1414));
        assert!(!shape_ge(&t, &pad, 1415));
        // segment through the pad
        let x = cap(0, 2500, 5000, 2500, 0);
        assert!(!shape_ge(&x, &pad, 0 + 1));
        assert!(shapes_touch(&x, &pad));
        // general polygon with a hole: point in the hole is outside the material
        let g = PolyH::new(vec![
            vec![Pt::new(0, 0), Pt::new(10, 0), Pt::new(10, 10), Pt::new(0, 10)],
            vec![Pt::new(3, 3), Pt::new(3, 7), Pt::new(7, 7), Pt::new(7, 3)],
        ]);
        assert!(!g.contains(Pt::new(5, 5)));
        assert!(g.contains(Pt::new(1, 1)));
        let gs = Shape::General { poly: g, r: 0 };
        let dot = Shape::Circle { c: Pt::new(5, 5), r: 1 };
        assert!(shape_ge(&dot, &gs, 1)); // dist 2 >= 1 + 1
        assert!(!shape_ge(&dot, &gs, 2));
    }

    fn rect(x0: i64, y0: i64, x1: i64, y1: i64) -> Shape {
        Shape::Poly { pts: vec![Pt::new(x0, y0), Pt::new(x1, y0), Pt::new(x1, y1), Pt::new(x0, y1)], r: 0 }
    }

    /// KiCad joins two pads without a track only when their copper overlaps (D, PW-679; KiCad left all of these
    /// unconnected): tangent pads are two groups although `shapes_touch` holds.
    #[test]
    fn pads_joined_matches_kicad_cases() {
        // 0407 P3.1 / P5.1 (+3V3): two 1.9 mm round pins 1.9 mm apart
        let p3 = Shape::Circle { c: Pt::new(0, 0), r: 950_000 };
        let p5 = Shape::Circle { c: Pt::new(1_900_000, 0), r: 950_000 };
        assert!(shapes_touch(&p3, &p5));
        assert!(!pads_joined(&p3, &p5));
        // 1.1 um of overlap joins, 0.9 um does not (PAD_JOIN_MIN)
        assert!(pads_joined(&p3, &Shape::Circle { c: Pt::new(1_898_900, 0), r: 950_000 }));
        assert!(!pads_joined(&p3, &Shape::Circle { c: Pt::new(1_899_100, 0), r: 950_000 }));
        // 0643 R5.1 (GND, rect edge at y 122.5 mm) / REF**_51.1 (r 0.3 mm at y 122.2 mm)
        let r5 = rect(120_000_000, 122_500_000, 121_000_000, 123_500_000);
        let rf = Shape::Circle { c: Pt::new(120_500_000, 122_200_000), r: 300_000 };
        assert!(shapes_touch(&r5, &rf));
        assert!(!pads_joined(&r5, &rf));
        // two sharp rects: edge to edge (core distance 0 as for an overlap) is not joined; 2 um of overlap is
        let a = rect(0, 0, 1_000_000, 600_000);
        assert!(shapes_touch(&a, &rect(1_000_000, 0, 2_000_000, 600_000)));
        assert!(!pads_joined(&a, &rect(1_000_000, 0, 2_000_000, 600_000)));
        assert!(pads_joined(&a, &rect(998_000, 0, 2_000_000, 600_000)));
        assert!(!pads_joined(&a, &rect(999_500, 0, 2_000_000, 600_000)));
        // corner on corner (diagonal neighbours) is not joined
        assert!(!pads_joined(&a, &rect(1_000_000, 600_000, 2_000_000, 1_200_000)));
    }
}
