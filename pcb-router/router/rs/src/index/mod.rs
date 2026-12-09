//! Spatial indices (ARCH §1.4). rtree.rs: owner B. buckets.rs: owner C.
pub mod buckets;
pub mod rtree;

pub use buckets::{ItemId, RoutedGeom, RoutedIndex, RoutedItem};
pub use rtree::{RTree, StaticIndex};
