//! CLI: `pcbr <stage> ...` (API.md §3). Exit codes: 0 ok/clean, 1 violations or open nets,
//! 2 usage error or stage not implemented, 3 input error. The last stdout line is `RESULT stage=... k=v ...`.
use pcbr::board::Board;
use pcbr::check::Checker;
use pcbr::routes::Routes;
use pcbr::StageOpts;
use std::process::ExitCode;
use std::time::Instant;

const USAGE: &str = "usage:
  pcbr check  <board.pcbr> [<in.routes>] [--report <file>]
  pcbr detail <board.pcbr> <out.routes> [--pre <fixed.routes>] [--threads N] [--time-limit S]
  pcbr opt    <board.pcbr> <in.routes> <out.routes> [--threads N] [--time-limit S]
  pcbr deadend <board.pcbr> <in.routes> <out.routes>   (PCBR_DRCFIX dead-end trim alone, guarded as in opt)
  pcbr trimfinal <board.pcbr> <in.routes> <out.routes>   (PCBR_TRIM_FINAL: the final-output trim, pad groups kept)
  pcbr info   <board.pcbr>
  pcbr length <board.pcbr> <in.routes> [--report <file>]
  pcbr pair   <board.pcbr> <human.routes> <out.routes> [--report <file>] [--time-limit S]
  pcbr pairopen <board.pcbr> <routes>   (per DIFFPAIR: OPEN <p> <n> <open pad groups P> <N>, KiCad's rules)
  pcbr escape <board.pcbr> <plan.txt> <out.routes> [--pre <fixed.routes>] [--report <file>] [--time-limit S] [--threads N]
  pcbr tune   untune|tune|eval ...   (S4, tune.rs: its own arguments)
  pcbr global <board.pcbr> <out.routes> ...   (not implemented yet)";

struct Args {
    pos: Vec<String>,
    report: Option<String>,
    opts: StageOpts,
}

fn parse_args(v: &[String]) -> Result<Args, String> {
    let mut a = Args { pos: Vec::new(), report: None, opts: StageOpts::default() };
    let mut i = 0;
    while i < v.len() {
        let s = &v[i];
        let mut val = || -> Result<String, String> {
            i += 1;
            v.get(i).cloned().ok_or_else(|| format!("{} needs a value", s))
        };
        match s.as_str() {
            "--report" => a.report = Some(val()?),
            "--pre" => a.opts.pre = Some(val()?),
            "--threads" => a.opts.threads = val()?.parse().map_err(|_| "bad --threads")?,
            "--time-limit" => a.opts.time_limit_s = val()?.parse().map_err(|_| "bad --time-limit")?,
            _ if s.starts_with("--") => return Err(format!("unknown option {}", s)),
            _ => a.pos.push(s.clone()),
        }
        i += 1;
    }
    Ok(a)
}

fn load_board(path: &str) -> Result<Board, ExitCode> {
    Board::read(path).map_err(|e| {
        eprintln!("pcbr: {}", e);
        ExitCode::from(3)
    })
}

fn load_routes(path: &str, b: &Board) -> Result<Routes, ExitCode> {
    let r = Routes::read(path).map_err(|e| {
        eprintln!("pcbr: {}", e);
        ExitCode::from(3)
    })?;
    if r.source != 0 && r.source != b.hash {
        eprintln!("pcbr: warning: {} was made for another board.pcbr (SOURCE {:016x} != {:016x})", path, r.source, b.hash);
    }
    for t in &r.tracks {
        if t.net as usize >= b.nets.len() || t.layer as usize >= b.layers.len() {
            eprintln!("pcbr: {}: track with undefined net or layer", path);
            return Err(ExitCode::from(3));
        }
    }
    for v in &r.vias {
        if v.net as usize >= b.nets.len() || v.span as usize >= b.spans.len() {
            eprintln!("pcbr: {}: via with undefined net or span", path);
            return Err(ExitCode::from(3));
        }
    }
    Ok(r)
}

fn run(argv: Vec<String>) -> ExitCode {
    let t0 = Instant::now();
    if argv.len() < 2 {
        eprintln!("{}", USAGE);
        return ExitCode::from(2);
    }
    let stage = argv[1].clone();
    // S4 length tuning parses its own arguments (tune.rs: untune | tune | eval)
    if stage == "tune" {
        return ExitCode::from(pcbr::tune::cli(&argv[2..]));
    }
    let args = match parse_args(&argv[2..]) {
        Ok(a) => a,
        Err(e) => {
            eprintln!("pcbr: {}\n{}", e, USAGE);
            return ExitCode::from(2);
        }
    };
    let need = |n: usize| -> Result<(), ExitCode> {
        if args.pos.len() < n {
            eprintln!("{}", USAGE);
            Err(ExitCode::from(2))
        } else {
            Ok(())
        }
    };
    macro_rules! tryx {
        ($e:expr) => {
            match $e {
                Ok(v) => v,
                Err(c) => return c,
            }
        };
    }
    match stage.as_str() {
        "info" => {
            tryx!(need(1));
            let b = tryx!(load_board(&args.pos[0]));
            println!(
                "RESULT stage=info board={} layers={} spans={} classes={} profiles={} nets={} fps={} pads={} holes={} statics={} unknown_records={} hash={:016x}",
                b.name, b.layers.len(), b.spans.len(), b.classes.len(), b.profiles.len(), b.nets.len(), b.fps.len(), b.pads.len(), b.holes.len(), b.statics.len(), b.unknown_records, b.hash
            );
            ExitCode::SUCCESS
        }
        "check" => {
            tryx!(need(1));
            let b = tryx!(load_board(&args.pos[0]));
            let routes = match args.pos.get(1) {
                Some(p) => Some(tryx!(load_routes(p, &b))),
                None => None,
            };
            let mut chk = Checker::new(b);
            let (items, viol) = match &routes {
                Some(r) => (r.tracks.len() + r.vias.len(), chk.check_routes(r)),
                None => (0, Vec::new()),
            };
            let mut text = String::new();
            let mut bad_items = std::collections::HashSet::new();
            for v in &viol {
                text.push_str(&format!("VIOL {} {} {} {}\n", v.rel, v.a, v.b, v.layer));
                bad_items.insert(v.a.clone());
                if v.b.starts_with('T') || v.b.starts_with('V') {
                    bad_items.insert(v.b.clone());
                }
            }
            if std::env::var("PCBR_TH_DEBUG").is_ok() && routes.is_some() {
                // relation 8 per THERMAL record: avail, alive, manual, per-spoke alive bits (1 = alive, 0 = cut, - = n/a)
                for st in chk.thermal_status() {
                    let th = &chk.board.thermals[st.idx];
                    // mutual spokes: M alive / m cut
                    let bits: String = (0..th.spokes.len())
                        .map(|i| match (th.spokes[i].avail, st.alive_mask >> i & 1 == 1, th.spokes[i].mutual) {
                            (false, _, _) => '-',
                            (true, true, false) => '1',
                            (true, false, false) => '0',
                            (true, true, true) => 'M',
                            (true, false, true) => 'm',
                        })
                        .collect();
                    text.push_str(&format!(
                        "THERM {} PAD{} ZONE{} {} {} {} {} {} {:?} fill={} island={}\n",
                        st.idx, th.pid, th.zone, th.layer, st.avail, st.alive, st.manual, bits, st.free_w, st.fill, st.island
                    ));
                }
            }
            let summary = format!(
                "RESULT stage=check board={} items={} violations={} items_with_violation={} seconds={:.3}",
                chk.board.name,
                items,
                viol.len(),
                bad_items.len(),
                t0.elapsed().as_secs_f64()
            );
            match &args.report {
                Some(p) => {
                    if let Err(e) = std::fs::write(p, format!("{}{}\n", text, summary)) {
                        eprintln!("pcbr: {}: {}", p, e);
                        return ExitCode::from(3);
                    }
                }
                None => print!("{}", text),
            }
            println!("{}", summary);
            if viol.is_empty() {
                ExitCode::SUCCESS
            } else {
                ExitCode::from(1)
            }
        }
        "detail" => {
            tryx!(need(2));
            let b = tryx!(load_board(&args.pos[0]));
            let pre = match &args.opts.pre {
                Some(p) => Some(tryx!(load_routes(p, &b))),
                None => None,
            };
            let mut chk = Checker::new(b);
            if let Some(p) = &pre {
                let _ = chk.check_routes(p);
            }
            let r = pcbr::detail::run(&mut chk, &args.opts);
            if let Err(e) = r.write(&args.pos[1]) {
                eprintln!("pcbr: {}", e);
                return ExitCode::from(3);
            }
            println!(
                "RESULT stage=detail board={} tracks={} vias={} open={} seconds={:.3}",
                chk.board.name,
                r.tracks.len(),
                r.vias.len(),
                r.open.len(),
                t0.elapsed().as_secs_f64()
            );
            if r.open.is_empty() {
                ExitCode::SUCCESS
            } else {
                ExitCode::from(1)
            }
        }
        "opt" => {
            tryx!(need(3));
            let b = tryx!(load_board(&args.pos[0]));
            let input = tryx!(load_routes(&args.pos[1], &b));
            let mut chk = Checker::new(b);
            let r = pcbr::opt::run(&mut chk, &input, &args.opts);
            if let Err(e) = r.write(&args.pos[2]) {
                eprintln!("pcbr: {}", e);
                return ExitCode::from(3);
            }
            println!(
                "RESULT stage=opt board={} tracks={} vias={} open={} seconds={:.3}",
                chk.board.name,
                r.tracks.len(),
                r.vias.len(),
                r.open.len(),
                t0.elapsed().as_secs_f64()
            );
            if r.open.is_empty() {
                ExitCode::SUCCESS
            } else {
                ExitCode::from(1)
            }
        }
        "deadend" => {
            // the dead-end trim of `pcbr opt` under PCBR_DRCFIX=1, on a routes file as it is (any env)
            tryx!(need(3));
            let b = tryx!(load_board(&args.pos[0]));
            let input = tryx!(load_routes(&args.pos[1], &b));
            let chk = Checker::new(b);
            let (r, st) = pcbr::opt::deadend_guarded(&chk, &input);
            if let Err(e) = r.write(&args.pos[2]) {
                eprintln!("pcbr: {}", e);
                return ExitCode::from(3);
            }
            // pad groups per net before and after (our topology and the trim's KiCad-like model agree on no change)
            let g0 = pcbr::opt::pad_groups(&chk.board, &input);
            let g1 = pcbr::opt::pad_groups(&chk.board, &r);
            let changed: Vec<usize> = (0..g0.len()).filter(|&n| g0[n] != g1[n]).collect();
            for &n in &changed {
                println!("GROUPS {} {} -> {}", n, g0[n], g1[n]);
            }
            println!(
                "RESULT stage=deadend board={} tracks_in={} vias_in={} dangling_in={} tracks_removed={} vias_removed={} dangling_left={} nets={} reverted_nets={} guard_nets={} dropped={} viol_after={} groups_changed={} seconds={:.3}",
                chk.board.name,
                input.tracks.len(),
                input.vias.len(),
                st.before,
                st.tracks,
                st.vias,
                st.left,
                st.nets,
                st.reverted,
                st.guard_nets,
                st.dropped as u8,
                st.viol_after.map_or("-".to_string(), |v| v.to_string()),
                changed.len(),
                t0.elapsed().as_secs_f64()
            );
            ExitCode::SUCCESS
        }
        "trimfinal" => {
            // PCBR_TRIM_FINAL=1 (pipeline.py _trim_final): the final-output trim (opt/deadend.rs trim_final), any env.
            // The written file is the input without the removed items and with trimfinal_* STATs, or the input as it
            // is (kept_input=1) when the trim was dropped or a net's pad groups would change.
            tryx!(need(3));
            let b = tryx!(load_board(&args.pos[0]));
            let input = tryx!(load_routes(&args.pos[1], &b));
            let chk = Checker::new(b);
            let (cand, st) = pcbr::opt::deadend_final(&chk, &input);
            let g0 = pcbr::opt::pad_groups(&chk.board, &input);
            let g1 = pcbr::opt::pad_groups(&chk.board, &cand);
            let changed: Vec<usize> = (0..g0.len()).filter(|&n| g0[n] != g1[n]).collect();
            for &n in &changed {
                println!("GROUPS {} {} -> {}", n, g0[n], g1[n]);
            }
            let keep_input = st.dropped || !changed.is_empty();
            let mut out = if keep_input { input.clone() } else { cand };
            let (rt, rv) = (input.tracks.len() - out.tracks.len(), input.vias.len() - out.vias.len());
            out.stats.retain(|(k, _)| !k.starts_with("trimfinal_"));
            out.stat("trimfinal_tracks", rt);
            out.stat("trimfinal_vias", rv);
            out.stat("trimfinal_nets", if keep_input { 0 } else { st.nets });
            out.stat("trimfinal_islands", if keep_input { 0 } else { st.islands });
            out.stat("trimfinal_pinned_outline", st.pinned_outline);
            out.stat("trimfinal_reverted_nets", st.reverted);
            out.stat("trimfinal_guard_nets", st.guard_nets);
            out.stat("trimfinal_dropped", st.dropped as u8);
            out.stat("trimfinal_kept_input", keep_input as u8);
            out.stat("trimfinal_dangling_in", st.before);
            out.stat("trimfinal_dangling_left", st.left);
            if let Err(e) = out.write(&args.pos[2]) {
                eprintln!("pcbr: {}", e);
                return ExitCode::from(3);
            }
            println!(
                "RESULT stage=trimfinal board={} tracks_in={} vias_in={} dangling_in={} tracks_removed={} vias_removed={} islands={} dangling_left={} pinned_outline={} nets={} reverted_nets={} guard_nets={} dropped={} kept_input={} viol_after={} groups_changed={} seconds={:.3}",
                chk.board.name,
                input.tracks.len(),
                input.vias.len(),
                st.before,
                rt,
                rv,
                if keep_input { 0 } else { st.islands },
                st.left,
                st.pinned_outline,
                if keep_input { 0 } else { st.nets },
                st.reverted,
                st.guard_nets,
                st.dropped as u8,
                keep_input as u8,
                st.viol_after.map_or("-".to_string(), |v| v.to_string()),
                changed.len(),
                t0.elapsed().as_secs_f64()
            );
            ExitCode::SUCCESS
        }
        "length" => {
            // KiCad 9 DRC lengths: per-net length, per diff pair coupled segments and uncoupled length (M0b)
            tryx!(need(2));
            let b = tryx!(load_board(&args.pos[0]));
            let r = tryx!(load_routes(&args.pos[1], &b));
            let nn = b.nets.len();
            let eps = b.rules.kicad_eps;
            let mut chk = Checker::new(b);
            let (ids_t, _) = chk.load_routes(&r);
            let mut text = String::new();
            let nl = pcbr::length::drc_net_lengths(&chk.board, &r);
            debug_assert_eq!(nl.len(), nn);
            for (i, l) in nl.iter().enumerate() {
                if *l > 0.0 {
                    text.push_str(&format!("NETLEN {} {} {:.1}\n", i, pcbr::board::encode_str(&chk.board.nets[i].name), l));
                }
            }
            let pairs = pcbr::length::diff_pairs(&chk);
            for &(p, n) in &pairs {
                let d = pcbr::length::diff_pair(&chk, &r, &ids_t, p, n, None, eps);
                for c in &d.coupled {
                    text.push_str(&format!("DPGAP {} {} T{} T{} {} {} {}\n", p, n, c.tp, c.tn, c.layer, c.gap, c.len_n));
                }
                text.push_str(&format!("DPUNC {} {} {} {} {} {}\n", p, n, d.total_p, d.total_n, d.total_coupled, d.uncoupled));
            }
            let rl = pcbr::length::rule_lengths(&chk.board, &r);
            let dash = |v: Option<i64>| v.map_or("-".to_string(), |x| x.to_string());
            for x in &rl {
                text.push_str(&format!(
                    "RULELEN {} {} {} {} {:.1} {} {} {} {}\n",
                    x.k,
                    pcbr::board::encode_str(&x.name),
                    x.net,
                    pcbr::board::encode_str(&chk.board.nets[x.net as usize].name),
                    x.total,
                    x.items,
                    dash(x.min),
                    dash(x.max),
                    x.violation as u8
                ));
            }
            if let Ok(s) = std::env::var("PCBR_FT_DEBUG") {
                if let Ok(net) = s.parse::<u32>() {
                    text.push_str(&pcbr::length::dbg_fromto(&chk.board, &r, net));
                }
            }
            let summary = format!(
                "RESULT stage=length board={} nets={} pairs={} rule_lengths={} rule_violations={} seconds={:.3}",
                chk.board.name,
                nl.iter().filter(|l| **l > 0.0).count(),
                pairs.len(),
                rl.len(),
                rl.iter().filter(|x| x.violation).count(),
                t0.elapsed().as_secs_f64()
            );
            match &args.report {
                Some(p) => {
                    if let Err(e) = std::fs::write(p, format!("{}{}\n", text, summary)) {
                        eprintln!("pcbr: {}: {}", p, e);
                        return ExitCode::from(3);
                    }
                }
                None => print!("{}", text),
            }
            println!("{}", summary);
            ExitCode::SUCCESS
        }
        "pairopen" => {
            // connectivity of every diff pair's nets in a routes file, KiCad's rules (length::net_open): one line
            // per DIFFPAIR, "OPEN <p> <n> <open P> <open N>" (pair_m5.py --rescore: KiCad's own unconnected list is
            // capped at 499 items, which a pair-only board's unrouted nets fill)
            // The vias are counted as the judge's board has them: harness\kexport.apply writes every via with no
            // remove-unused-layers mode (flashed on every layer), so the VFLASH records of kept human escape vias do
            // not reach it (results\M5\NOTES.md §12: H42 PA_AUX, PCIE_CLK_JHL, a track ending in an escape via's L5
            // annulus, which KiCad joins on the judged board).
            tryx!(need(2));
            let b = tryx!(load_board(&args.pos[0]));
            let mut r = tryx!(load_routes(&args.pos[1], &b));
            r.vflash.clear();
            let mut text = String::new();
            for &(p, n) in &b.diff_pairs {
                text.push_str(&format!("OPEN {} {} {} {}\n", p, n, pcbr::length::net_open(&b, &r, p), pcbr::length::net_open(&b, &r, n)));
            }
            print!("{}", text);
            ExitCode::SUCCESS
        }
        "pair" => {
            // standalone diff-pair routing (M5 prep): only the pairs, on the bare board, array balls from the
            // human's escapes (kept, flag F); per-pair table in the report
            // the fallback pair widths (ARCH A15): G1, the class's DRC minimum, by default; PCBR_HUMAN_REF=1
            // (measurement only) uses the human's own widths: the board's PAIRGEO records (FORMAT item 29), or an
            // optional 4th positional PAIRW side file (boards without PAIRGEO). PCBR_PAIR_HGEO=0: net-class only
            tryx!(need(3));
            let mut b = tryx!(load_board(&args.pos[0]));
            // PE1 (PCBR_PAIR_ESC=ball): the second argument is a pre-route file or `-` (none); human copper (flag H) in
            // it ends the run (exit 3), and there is no fallback geometry (no G1 widths: `hw` empty)
            let pe1 = std::env::var("PCBR_PAIR_ESC").is_ok_and(|s| s == "ball");
            let human = if pe1 && args.pos[1] == "-" { pcbr::routes::Routes::new(b.hash, "pre") } else { tryx!(load_routes(&args.pos[1], &b)) };
            if pe1 && (human.tracks.iter().any(|t| t.flags.contains('H')) || human.vias.iter().any(|v| v.flags.contains('H'))) {
                eprintln!("pcbr: pair: PCBR_PAIR_ESC=ball reads no human copper, and {} has flag H items", args.pos[1]);
                return ExitCode::from(3);
            }
            let href = pcbr::pair::human_ref();
            if !href && args.pos.get(3).is_some() {
                eprintln!("pcbr: pair: the PAIRW side file is human data; ignored without PCBR_HUMAN_REF=1");
            }
            let hw = match args.pos.get(3) {
                _ if pe1 => Default::default(),
                _ if std::env::var("PCBR_PAIR_HGEO").is_ok_and(|s| s == "0") => Default::default(),
                _ if !href => pcbr::pair::min_width_profiles(&mut b),
                Some(p) => tryx!(pcbr::pair::load_pair_widths(&mut b, p).map_err(|e| {
                    eprintln!("pcbr: {}", e);
                    ExitCode::from(3)
                })),
                None => pcbr::pair::pairgeo_widths(&mut b),
            };
            let mut chk = Checker::new(b);
            let (r, stats, text) = pcbr::pair::run_standalone(&mut chk, &human, args.opts.time_limit_s, &hw);
            if let Err(e) = r.write(&args.pos[2]) {
                eprintln!("pcbr: {}", e);
                return ExitCode::from(3);
            }
            let summary = format!(
                "RESULT stage=pair board={} pairs={} routed={} clean={} tracks={} vias={} seconds={:.3}",
                chk.board.name,
                stats.len(),
                stats.iter().filter(|s| s.routed).count(),
                stats.iter().filter(|s| s.clean).count(),
                r.tracks.len(),
                r.vias.len(),
                t0.elapsed().as_secs_f64()
            );
            match &args.report {
                Some(p) => {
                    if let Err(e) = std::fs::write(p, format!("{}{}\n", text, summary)) {
                        eprintln!("pcbr: {}: {}", p, e);
                        return ExitCode::from(3);
                    }
                }
                None => print!("{}", text),
            }
            println!("{}", summary);
            if stats.iter().all(|s| s.clean) {
                ExitCode::SUCCESS
            } else {
                ExitCode::from(1)
            }
        }
        "escape" => {
            // S1 (E's escape.rs): realise an escape plan; writes the routes with the S2/S3 hand-over records
            // (ARRAY, SLOT, SERVED, NOESC) and prints the RESULT line; exit 0 all escaped, 1 some NOESC, 3 error
            tryx!(need(3));
            ExitCode::from(pcbr::escape::cli(&args.pos[0], &args.pos[1], &args.pos[2], args.report.as_deref(), &args.opts))
        }
        "global" => {
            eprintln!("pcbr: stage '{}' not implemented yet", stage);
            println!("RESULT stage={} status=not_implemented", stage);
            ExitCode::from(2)
        }
        _ => {
            eprintln!("pcbr: unknown stage '{}'\n{}", stage, USAGE);
            ExitCode::from(2)
        }
    }
}

fn main() -> ExitCode {
    run(std::env::args().collect())
}
