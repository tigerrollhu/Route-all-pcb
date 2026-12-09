//! Primitives. Every shape = core (point, segment, convex polygon, polygon with holes)
//! grown by a radius r >= 0 (FORMAT.md §0 "Shapes").
use super::poly::PolyH;

/// Coordinates must satisfy |x|,|y| <= COORD_LIMIT so that every exact test fits in i128.
pub const COORD_LIMIT: i64 = 1 << 30;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Default, PartialOrd, Ord)]
pub struct Pt {
    pub x: i64,
    pub y: i64,
}

impl Pt {
    #[inline]
    pub const fn new(x: i64, y: i64) -> Pt {
        Pt { x, y }
    }
}

/// Axis-aligned box, inclusive bounds.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct BBox {
    pub x0: i64,
    pub y0: i64,
    pub x1: i64,
    pub y1: i64,
}

impl BBox {
    pub const EMPTY: BBox = BBox { x0: i64::MAX, y0: i64::MAX, x1: i64::MIN, y1: i64::MIN };

    pub fn of_pt(p: Pt) -> BBox {
        BBox { x0: p.x, y0: p.y, x1: p.x, y1: p.y }
    }
    pub fn of_seg(a: Pt, b: Pt) -> BBox {
        BBox { x0: a.x.min(b.x), y0: a.y.min(b.y), x1: a.x.max(b.x), y1: a.y.max(b.y) }
    }
    pub fn add_pt(&mut self, p: Pt) {
        self.x0 = self.x0.min(p.x);
        self.y0 = self.y0.min(p.y);
        self.x1 = self.x1.max(p.x);
        self.y1 = self.y1.max(p.y);
    }
    pub fn union(&self, o: &BBox) -> BBox {
        BBox { x0: self.x0.min(o.x0), y0: self.y0.min(o.y0), x1: self.x1.max(o.x1), y1: self.y1.max(o.y1) }
    }
    pub fn inflate(&self, d: i64) -> BBox {
        BBox { x0: self.x0 - d, y0: self.y0 - d, x1: self.x1 + d, y1: self.y1 + d }
    }
    #[inline]
    pub fn overlaps(&self, o: &BBox) -> bool {
        self.x0 <= o.x1 && o.x0 <= self.x1 && self.y0 <= o.y1 && o.y0 <= self.y1
    }
    pub fn is_empty(&self) -> bool {
        self.x0 > self.x1 || self.y0 > self.y1
    }
    pub fn cx(&self) -> i64 {
        self.x0 / 2 + self.x1 / 2
    }
    pub fn cy(&self) -> i64 {
        self.y0 / 2 + self.y1 / 2
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Shape {
    /// Disc: centre + radius.
    Circle { c: Pt, r: i64 },
    /// Segment with round ends (track, oval pad, slot).
    Capsule { a: Pt, b: Pt, r: i64 },
    /// Convex polygon, CCW, >= 3 vertices, grown by r (roundrect = inner rect + r).
    Poly { pts: Vec<Pt>, r: i64 },
    /// Polygon with holes (need not be convex), grown by r.
    General { poly: PolyH, r: i64 },
}

impl Shape {
    pub fn radius(&self) -> i64 {
        match self {
            Shape::Circle { r, .. } | Shape::Capsule { r, .. } | Shape::Poly { r, .. } | Shape::General { r, .. } => *r,
        }
    }
    /// Bounding box of the core grown by r.
    pub fn bbox(&self) -> BBox {
        let (b, r) = match self {
            Shape::Circle { c, r } => (BBox::of_pt(*c), *r),
            Shape::Capsule { a, b, r } => (BBox::of_seg(*a, *b), *r),
            Shape::Poly { pts, r } => {
                let mut bb = BBox::EMPTY;
                for p in pts {
                    bb.add_pt(*p);
                }
                (bb, *r)
            }
            Shape::General { poly, r } => (poly.bbox(), *r),
        };
        b.inflate(r)
    }
    /// A representative interior point of the core (used for containment tests).
    pub fn anchor(&self) -> Pt {
        match self {
            Shape::Circle { c, .. } => *c,
            Shape::Capsule { a, .. } => *a,
            Shape::Poly { pts, .. } => pts[0],
            Shape::General { poly, .. } => poly.rings[0][0],
        }
    }
    /// All core vertices (for containment of the whole item).
    pub fn core_points(&self) -> Vec<Pt> {
        match self {
            Shape::Circle { c, .. } => vec![*c],
            Shape::Capsule { a, b, .. } => vec![*a, *b],
            Shape::Poly { pts, .. } => pts.clone(),
            Shape::General { poly, .. } => poly.rings.iter().flatten().copied().collect(),
        }
    }
}
