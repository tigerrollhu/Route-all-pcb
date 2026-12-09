//! pcbr: PCB autorouter core. Module owners and the frozen cross-module API: router\API.md.
//! File formats: router\FORMAT.md.
pub mod board;
pub mod check;
pub mod geom;
pub mod index;
pub mod length;
pub mod routes;

pub mod astar;
pub mod detail;
pub mod lattice;

pub mod chain;
pub mod escape;
pub mod global;
pub mod opt;
pub mod pair;
pub mod planes;
pub mod tune;

/// Options every stage receives from the CLI.
#[derive(Clone, Debug)]
pub struct StageOpts {
    pub threads: usize,
    /// wall-clock limit for the stage in seconds (0 = none)
    pub time_limit_s: f64,
    /// fixed pre-routes loaded before the stage runs
    pub pre: Option<String>,
}

impl Default for StageOpts {
    fn default() -> Self {
        StageOpts { threads: 1, time_limit_s: 0.0, pre: None }
    }
}
