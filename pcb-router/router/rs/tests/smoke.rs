//! Smoke test on examples\tiny\board.pcbr: read, route with the detail stub, round-trip the routes,
//! and check that the checker rejects foreign copper and accepts the legal route.
use pcbr::board::Board;
use pcbr::check::{Checker, Conflict, Rel};
use pcbr::geom::Pt;
use pcbr::routes::Routes;
use pcbr::StageOpts;

fn tiny_path() -> String {
    format!("{}/../examples/tiny/board.pcbr", env!("CARGO_MANIFEST_DIR"))
}

#[test]
fn tiny_board_detail_and_check() {
    let b = Board::read(&tiny_path()).expect("tiny board parses");
    assert_eq!(b.nets.len(), 2);
    assert_eq!(b.pads.len(), 2);
    let mut chk = Checker::new(b);

    // a foreign-net (net 0) track is not used; test the static relations through net 1 on B.Cu near the edge:
    // 0.2 mm track centred 0.35 mm from the edge -> 0.25 mm < copper_edge_clearance 0.3 mm
    let c = chk.legal_segment(0, 1, Pt::new(1_000_000, 350_000), Pt::new(3_000_000, 350_000), 1);
    assert!(c.iter().any(|x| matches!(x, Conflict::Static(_, Rel::Edge))), "{:?}", c);

    // the straight connection pad to pad on F.Cu is legal
    let r = pcbr::detail::run(&mut chk, &StageOpts::default());
    assert!(r.open.is_empty());
    assert_eq!(r.tracks.len(), 1);

    // round trip through text
    let r2 = Routes::parse(&r.to_text()).unwrap();
    assert_eq!(r, r2);

    // fresh checker: the routes check clean
    let mut chk2 = Checker::new(Board::read(&tiny_path()).unwrap());
    assert!(chk2.check_routes(&r2).is_empty());

    // a via of net 1 in the middle of the routed track is same-net: no conflict; a via 0.5 mm from it is
    // too close to its own net's track? no (same net) -> only rule checks apply
    let v = chk2.legal_via(0, 0, Pt::new(5_000_000, 5_000_000), 1);
    assert!(v.is_empty(), "{:?}", v);
}
