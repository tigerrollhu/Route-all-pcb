//! PCBR_S3_BATCHKEEP (NB_CHECK_ab82fe5 B3) on a 10 x 8 mm two-layer board (F.Cu + B.Cu, 0.2 / 0.2 mm tracks, vias
//! 0.6 / 0.3 mm, round F.Cu SMD pads of 0.3 mm radius). The switch is set on the S3 value, not in the environment
//! (tests run in parallel).
use super::*;

/// The board with net i + 1 = `nets[i]` (`<name> <cls> <vcap> <kind>`) and one pad per (net, x mm, y mm).
fn board(nets: &[&str], pads: &[(u32, f64, f64)]) -> Board {
    let nm = |v: f64| (v * 1e6).round() as i64;
    let mut s = String::from(
        "PCBR 1\nBOARD batchkeep\nSOURCE hand-written\nRULE min_clearance 200000\nRULE min_track_width 200000\n\
         RULE hole_clearance 250000\nRULE hole_to_hole 250000\nRULE copper_edge_clearance 300000\nRULE mask_to_copper 0\n\
         RULE via_mask_margin -1\nRULE eps 0\nLAYER 0 0 F.Cu signal S\nLAYER 1 2 B.Cu signal S\nSPAN 0 0 1 through\n\
         CLASS 0 Default\nPROFILE 0 0 200000 200000\nTRACKRULE 0 * 0 200000 200000 200000 250000 300000 0 -1\n\
         VIARULE 0 0 0 600000 300000 200000 250000 250000 300000\nREGION 0 I * board\nNET 0 % 0 0 X\n",
    );
    for (i, n) in nets.iter().enumerate() {
        s += &format!("NET {} {}\n", i + 1, n);
    }
    for (i, &(_, x, y)) in pads.iter().enumerate() {
        s += &format!("FP {} P{} {} {} 0 F 0\n", i, i, nm(x), nm(y));
    }
    for (i, &(n, x, y)) in pads.iter().enumerate() {
        s += &format!("PAD {} {} 1 {} {} {} smd 0\nCU P {} 0 {} 200000 250000 C {} {} 300000\nMASK {} 0 C {} {} 350000\n",
                      i, i, n, nm(x), nm(y), i, n, nm(x), nm(y), i, nm(x), nm(y));
    }
    s += "OUTLINE 1 4 0 0 10000000 0 10000000 8000000 0 8000000\nEDGE 0 K 0 0 10000000 0 50000\n\
          EDGE 1 K 10000000 0 10000000 8000000 50000\nEDGE 2 K 10000000 8000000 0 8000000 50000\n\
          EDGE 3 K 0 8000000 0 0 50000\nEND\n";
    Board::parse(&s).unwrap()
}

/// S3's index of board net `net`.
fn ni_of(s3: &S3, net: NetId) -> usize {
    s3.nets.iter().position(|n| n.net == net).unwrap()
}

/// A negotiation plan the deadline cut short before its first piece (plan_net_x's `time` break).
fn cut_plan() -> NetRt {
    NetRt { reason: "time", ..Default::default() }
}

/// The STAT value of `k` in a bk_stats read-out.
fn val(st: &[(String, usize)], k: &str) -> usize {
    st.iter().find(|(a, _)| a == k).map(|(_, v)| *v).unwrap_or_else(|| panic!("no {} in {:?}", k, st))
}

/// Net A (3 pads on y = 2 mm) routed, ripped; net C then routed across A's old path (x = 7 mm); A's re-plan is cut
/// with no piece. bk_keep_time gives A its old copper minus the pieces C's copper now conflicts with: legal (no
/// conflict left), two of A's three pads joined again (open connections 2 -> 1), counted under A's kind. Then the
/// output read-out, one case each: (S) repair rips A and puts the restored copper back: kept; (Z) strict mode rips
/// A and leaves it empty: lost in strict mode, 1 connection; (S) repair rips A and routes it strictly to complete:
/// replaced.
#[test]
fn time_cut_net_gets_legal_old_copper() {
    for (case, kind) in ['S', 'Z', 'S'].into_iter().enumerate() {
        let b = board(&[&format!("A 0 -1 {}", kind), "C 0 -1 S"], &[(1, 1.5, 2.0), (1, 5.0, 2.0), (1, 8.5, 2.0), (2, 7.0, 0.8), (2, 7.0, 6.5)]);
        let mut chk = Checker::new(b);
        let mut s3 = S3::new(&chk, 36.0, 1, None);
        s3.batchkeep = true;
        s3.bk_attempt();
        let (a, c) = (ni_of(&s3, 1), ni_of(&s3, 2));
        assert!(s3.route_net(&mut chk, a, false, 1.0));
        let old = s3.snapshot(a);
        s3.rip(&mut chk, a);
        assert!(s3.route_net(&mut chk, c, false, 1.0));
        s3.commit_plan(&mut chk, a, cut_plan());
        assert_eq!(s3.open_connections(a), 2);
        s3.bk_keep_time(&mut chk, a, old.clone());
        let z = (kind == 'Z') as usize;
        assert!(s3.scan(&chk, a).0.is_empty(), "restored copper conflicts");
        assert!(s3.scan(&chk, c).0.is_empty());
        assert_eq!(s3.open_connections(a), 1);
        assert!(!s3.rts[a].complete);
        assert_eq!(s3.rts[a].reason, "time");
        let kept = s3.rts[a].pieces.len();
        assert!(kept > 0 && kept < old.pieces.len(), "kept {} of {}", kept, old.pieces.len());
        assert_eq!(s3.bk[z], [1, 1, 1, 1, kept, old.pieces.len() - kept]);
        assert_eq!(s3.bk[1 - z], [0; 6]);
        assert_eq!((s3.bk_mark[a], s3.bk_mark[c], s3.bk_net.len()), (1, 0, 1));
        assert_eq!((s3.bk_net[0].ni, s3.bk_net[0].z, s3.bk_net[0].open, s3.bk_net[0].last), (a, z, 1, 0));
        let snap = s3.snapshot(a);
        s3.restore(&mut chk, a, snap);
        assert_eq!(s3.bk_net[0].last, 0, "a rip in negotiation (stage 0) is not recorded");
        match case {
            0 => {
                s3.bk_stage = 2;
                let before = s3.snapshot(a);
                s3.rip(&mut chk, a);
                s3.restore(&mut chk, a, before);
            }
            1 => {
                s3.bk_stage = 1;
                s3.rip(&mut chk, a);
            }
            _ => {
                s3.bk_stage = 2;
                s3.rip(&mut chk, a);
                assert!(s3.route_net(&mut chk, a, true, 0.0));
            }
        }
        assert_eq!(s3.bk_net[0].last, s3.bk_stage);
        let k = if kind == 'Z' { "z" } else { "other" };
        let st = s3.bk_stats(0);
        assert_eq!(st.len(), 24);
        assert_eq!(val(&st, &format!("batchkeep_nets_{}", k)), 1);
        assert_eq!(val(&st, &format!("batchkeep_pieces_{}", k)), kept);
        let fin: Vec<usize> = BK_FINAL.iter().map(|n| val(&st, &format!("batchkeep_final_{}_{}", n, k))).collect();
        assert_eq!(fin, [[1, 0, 0, 0, 0, 0], [0, 0, 1, 0, 0, 1], [0, 1, 0, 0, 0, 0]][case], "case {}", case);
    }
}

/// Net A with two pads: its old copper minus the piece C crosses joins nothing, no better than the cut plan, so the
/// cut plan's copper (none) stays and nothing is restored or marked; a net that is complete or not cut by `time` is
/// left alone and not counted.
#[test]
fn time_cut_net_keeps_plan_when_old_is_no_better() {
    let b = board(&["A 0 -1 S", "C 0 -1 S"], &[(1, 1.5, 2.0), (1, 8.5, 2.0), (2, 7.0, 0.8), (2, 7.0, 6.5)]);
    let mut chk = Checker::new(b);
    let mut s3 = S3::new(&chk, 36.0, 1, None);
    s3.batchkeep = true;
    let (a, c) = (ni_of(&s3, 1), ni_of(&s3, 2));
    assert!(s3.route_net(&mut chk, a, false, 1.0));
    let old = s3.snapshot(a);
    s3.rip(&mut chk, a);
    let old_c = s3.snapshot(c);
    assert!(s3.route_net(&mut chk, c, false, 1.0));
    s3.bk_keep_time(&mut chk, c, old_c);
    assert_eq!(s3.bk, [[0; 6]; 2]);
    s3.commit_plan(&mut chk, a, cut_plan());
    s3.bk_keep_time(&mut chk, a, old);
    assert!(s3.rts[a].pieces.is_empty() && s3.rts[a].items.is_empty());
    assert_eq!((s3.rts[a].complete, s3.rts[a].reason), (false, "time"));
    assert_eq!(s3.open_connections(a), 1);
    assert_eq!(s3.bk[0], [1, 1, 0, 0, 0, 0]);
    assert!(s3.bk_mark.iter().all(|&m| m == 0) && s3.bk_net.is_empty());
    s3.rip(&mut chk, a);
    s3.commit_plan(&mut chk, a, cut_plan());
    s3.bk_keep_time(&mut chk, a, NetRt::default());
    assert_eq!(s3.bk[0], [2, 1, 0, 0, 0, 0]);
}

/// The read-out is the winning attempt's: each attempt's counters and restored nets are filed when the next attempt
/// starts (and at the read-out), and bk_stats takes the one at the winner's portfolio index. With the switch off,
/// bk_attempt files nothing.
#[test]
fn bk_stats_take_the_winning_attempt() {
    let b = board(&["A 0 -1 S"], &[(1, 1.5, 2.0), (1, 8.5, 2.0)]);
    let chk = Checker::new(b);
    let mut s3 = S3::new(&chk, 36.0, 1, None);
    s3.bk_attempt();
    assert!(!s3.bk_open && s3.bk_att.is_empty());
    s3.batchkeep = true;
    for (i, n) in [3usize, 5, 7].into_iter().enumerate() {
        s3.bk_attempt();
        assert_eq!(s3.bk_att.len(), i);
        s3.bk[0][BK_CUT] = n;
        s3.bk[1][BK_TRIED] = n + 1;
    }
    let st = s3.bk_stats(1);
    assert_eq!(s3.bk_att.len(), 3);
    assert_eq!((val(&st, "batchkeep_cut_other"), val(&st, "batchkeep_tried_z"), val(&st, "batchkeep_cut_z")), (5, 6, 0));
    assert_eq!(val(&s3.bk_stats(2), "batchkeep_cut_other"), 7);
    assert_eq!(s3.bk_att.len(), 3);
    assert_eq!(val(&s3.bk_stats(9), "batchkeep_cut_other"), 0);
}

/// Through route_many (overlapping batch, one thread): B (y = 4 mm, wall to wall) and A (x = 5 mm) are routed, A
/// strictly, under B. With the deadline at the work clock now, the batch rips both; round 1 plans both, commits B, and A's plan hits
/// B; round 2 plans A after the clock passed the deadline, so A's plan is cut before its first piece. Off: A ends
/// with no copper (OPEN `time`). On: A gets its old copper back whole (it does not touch B's new copper), is
/// complete again, and the read-out finds that copper on the output (final_kept).
#[test]
fn batch_cut_restores_old_copper() {
    for on in [false, true] {
        // B's pads 0.5 mm from the board edges: no room to pass them, so A's strict route crosses B on B.Cu
        let b = board(&["B 0 -1 S", "A 0 -1 S"], &[(1, 0.8, 4.0), (1, 9.2, 4.0), (2, 5.0, 0.8), (2, 5.0, 7.2)]);
        let mut chk = Checker::new(b);
        let mut s3 = S3::new(&chk, 36.0, 1, None);
        s3.batchkeep = on;
        s3.bk_attempt();
        let (bn, a) = (ni_of(&s3, 1), ni_of(&s3, 2));
        assert!(s3.route_net(&mut chk, bn, false, 1.0));
        assert!(s3.route_net(&mut chk, a, true, 0.0));
        assert!(s3.scan(&chk, a).0.is_empty() && s3.scan(&chk, bn).0.is_empty());
        let old = s3.snapshot(a);
        assert!(old.pieces.iter().any(|p| matches!(p, Piece::Via { .. })), "A must cross B on B.Cu");
        s3.batched = true;
        s3.overlap = true;
        s3.deadline = s3.elapsed();
        let r0 = s3.replans;
        s3.route_many(&mut chk, &[bn, a], false, 1.0);
        assert_eq!(s3.replans - r0, 1, "A's first plan must hit B");
        assert!(s3.rts[bn].complete);
        if !on {
            assert!(s3.rts[a].pieces.is_empty());
            assert_eq!((s3.rts[a].complete, s3.rts[a].reason), (false, "time"));
            assert_eq!(s3.bk, [[0; 6]; 2]);
            assert!(s3.bk_mark.is_empty() && s3.bk_net.is_empty() && !s3.bk_open);
            continue;
        }
        assert!(s3.rts[a].complete, "{}", s3.rts[a].reason);
        assert_eq!(s3.open_connections(a), 0);
        assert!(s3.scan(&chk, a).0.is_empty() && s3.scan(&chk, bn).0.is_empty());
        assert_eq!(s3.rts[a].pieces.len(), old.pieces.len());
        assert_eq!(s3.bk[0], [1, 1, 1, 1, old.pieces.len(), 0]);
        assert_eq!(s3.bk_mark[a], 1);
        let st = s3.bk_stats(0);
        assert_eq!((val(&st, "batchkeep_nets_other"), val(&st, "batchkeep_final_kept_other"), val(&st, "batchkeep_final_replaced_other")), (1, 1, 0));
        assert_eq!(val(&st, "batchkeep_nets_z"), 0);
    }
}
