//! Exact point-in-shape and disc-in-shape predicates used by S5 (pad connectivity, trim).
//! Owner: D. Integer arithmetic only (geom::dist), no floats in any accept/reject decision.
use crate::geom::dist::{core_cmp, pt_seg, Core};
use crate::geom::poly::convex_contains;
use crate::geom::{Pt, Shape};

#[inline]
fn d2(a: Pt, b: Pt) -> i128 {
    let dx = (a.x - b.x) as i128;
    let dy = (a.y - b.y) as i128;
    dx * dx + dy * dy
}

/// dist(p, core(s)) <= t, t >= 0 (an area core that contains p gives distance 0).
pub fn core_within(p: Pt, s: &Shape, t: i64) -> bool {
    if t < 0 {
        return false;
    }
    match s {
        Shape::Circle { c, .. } => d2(p, *c) <= (t as i128) * (t as i128),
        Shape::Capsule { a, b, .. } => !pt_seg(p, *a, *b, t, true),
        Shape::Poly { pts, .. } => convex_contains(pts, p) || (t > 0 && !core_cmp(&Core::Point(p), &Core::Convex(pts), t, true)),
        Shape::General { poly, .. } => poly.contains(p) || (t > 0 && !core_cmp(&Core::Point(p), &Core::General(poly), t, true)),
    }
}

/// p lies in the shape (core grown by its radius), boundary inclusive.
#[inline]
pub fn pt_in_shape(p: Pt, s: &Shape) -> bool {
    core_within(p, s, s.radius())
}

/// The disc of radius `rr` around `e` lies inside the shape. Exact for convex shapes
/// (circle, capsule, convex polygon); a sufficient condition for polygons with holes.
pub fn disc_in_shape(e: Pt, rr: i64, s: &Shape) -> bool {
    let rs = s.radius();
    if rs >= rr && core_within(e, s, rs - rr) {
        return true;
    }
    let need = rr - rs;
    if need <= 0 {
        return false; // e is farther than rs - rr from the core
    }
    match s {
        Shape::Poly { pts, .. } => {
            if !convex_contains(pts, e) {
                return false;
            }
            let n = pts.len();
            (0..n).all(|i| pt_seg(e, pts[i], pts[(i + 1) % n], need, false))
        }
        Shape::General { poly, .. } => poly.contains(e) && poly.edges().all(|(a, b)| pt_seg(e, a, b, need, false)),
        _ => false,
    }
}

/// Unit step vector (sign of dx, sign of dy) and number of steps of an octilinear segment.
#[inline]
pub fn oct_step(a: Pt, b: Pt) -> ((i64, i64), i64) {
    let dx = b.x - a.x;
    let dy = b.y - a.y;
    ((dx.signum(), dy.signum()), dx.abs().max(dy.abs()))
}

/// Shortest octilinear length between two points (nm, float: cost only).
#[inline]
pub fn oct_dist(a: Pt, b: Pt) -> f64 {
    let dx = (b.x - a.x).abs() as f64;
    let dy = (b.y - a.y).abs() as f64;
    dx.max(dy) + (std::f64::consts::SQRT_2 - 1.0) * dx.min(dy)
}

/// Euclidean length (nm, float: cost only).
#[inline]
pub fn elen(a: Pt, b: Pt) -> f64 {
    crate::length::seg_len(a, b)
}

/// Total Euclidean length of a polyline.
pub fn poly_len(pts: &[Pt]) -> f64 {
    pts.windows(2).map(|w| elen(w[0], w[1])).sum()
}

/// Octilinear vector test (zero excluded).
#[inline]
pub fn oct_vec(dx: i64, dy: i64) -> bool {
    (dx == 0 || dy == 0 || dx.abs() == dy.abs()) && (dx | dy) != 0
}

/// Drop repeated points and merge collinear runs of an octilinear polyline.
pub fn simplify(pts: &[Pt]) -> Vec<Pt> {
    let mut v: Vec<Pt> = Vec::with_capacity(pts.len());
    for &p in pts {
        if v.last() == Some(&p) {
            continue;
        }
        v.push(p);
        while v.len() >= 3 {
            let n = v.len();
            let (d1, _) = oct_step(v[n - 3], v[n - 2]);
            let (d2, _) = oct_step(v[n - 2], v[n - 1]);
            if d1 == d2 {
                v.remove(n - 2);
            } else {
                break;
            }
        }
    }
    v
}

/// Octilinear point lists from p to q: the direct segment when p-q is octilinear, else both doglegs.
pub fn oct_links(p: Pt, q: Pt) -> Vec<Vec<Pt>> {
    let dx = q.x - p.x;
    let dy = q.y - p.y;
    if oct_vec(dx, dy) {
        return vec![vec![p, q]];
    }
    let d = dx.abs().min(dy.abs());
    let diag = Pt::new(d * dx.signum(), d * dy.signum());
    let m1 = Pt::new(p.x + diag.x, p.y + diag.y);
    let m2 = Pt::new(q.x - diag.x, q.y - diag.y);
    vec![vec![p, m1, q], vec![p, m2, q]]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn disc_in_rect_and_circle() {
        let rect = Shape::Poly { pts: vec![Pt::new(0, 0), Pt::new(1000, 0), Pt::new(1000, 600), Pt::new(0, 600)], r: 0 };
        assert!(disc_in_shape(Pt::new(500, 300), 300, &rect));
        assert!(!disc_in_shape(Pt::new(500, 300), 301, &rect));
        assert!(disc_in_shape(Pt::new(700, 300), 300, &rect));
        assert!(!disc_in_shape(Pt::new(701, 300), 300, &rect));
        let rr = Shape::Poly { pts: vec![Pt::new(0, 0), Pt::new(1000, 0), Pt::new(1000, 600), Pt::new(0, 600)], r: 100 };
        assert!(disc_in_shape(Pt::new(1050, 300), 50, &rr));
        assert!(!disc_in_shape(Pt::new(1051, 300), 50, &rr));
        assert!(disc_in_shape(Pt::new(700, 300), 400, &rr));
        assert!(!disc_in_shape(Pt::new(701, 300), 400, &rr));
        let c = Shape::Circle { c: Pt::new(0, 0), r: 500 };
        assert!(disc_in_shape(Pt::new(300, 0), 200, &c));
        assert!(!disc_in_shape(Pt::new(301, 0), 200, &c));
        assert!(pt_in_shape(Pt::new(500, 0), &c));
        assert!(!pt_in_shape(Pt::new(501, 0), &c));
    }

    #[test]
    fn simplify_merges() {
        let v = simplify(&[Pt::new(0, 0), Pt::new(5, 0), Pt::new(9, 0), Pt::new(9, 0), Pt::new(12, 3)]);
        assert_eq!(v, vec![Pt::new(0, 0), Pt::new(9, 0), Pt::new(12, 3)]);
    }
}
