//! Exact geometry kernel (ARCH §1.2). Owner: B.
//! i64 nm coordinates, |x|,|y| <= 2^30; every accept/reject decision in i128, no floats.
pub mod dist;
pub mod poly;
pub mod prim;

pub use dist::{core_ge, pads_joined, shape_ge, shapes_touch, PAD_JOIN_MIN};
pub use poly::PolyH;
pub use prim::{BBox, Pt, Shape, COORD_LIMIT};
