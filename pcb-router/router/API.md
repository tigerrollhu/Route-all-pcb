# Module boundaries and frozen API (M1, 2026-11-13)

File formats: `FORMAT.md`. Design: `..\design\ARCH.md`. Edit only files you own; a change to a frozen signature below needs its owner and a line in the changelog at the end.

## 1. Owners

| owner | files |
|---|---|
| A | `py\ingest.py` (S0, KiCad python, `import kquiet` before `pcbnew`), `py\oracle.py` (§1.3), `py\pcbr_io.py`, `py\bench.py`, later `py\calib.py` |
| B | `FORMAT.md`, `API.md`, `rs\src\geom\*`, `rs\src\index\rtree.rs`, `rs\src\board.rs`, `rs\src\check.rs`, `rs\src\routes.rs`, `rs\src\length.rs`, `rs\src\lib.rs`, `rs\src\main.rs` (C may edit the `"detail"` arm, D the `"opt"` arm), `rs\tests\smoke.rs`, `examples\` |
| C | `rs\src\lattice.rs`, `rs\src\astar.rs`, `rs\src\detail.rs`, `rs\src\index\buckets.rs` (keep its pub API) |
| D | `rs\src\opt\*`, `py\signoff.py`, `py\pipeline.py` |
| later | `global.rs`, `escape.rs`, `pair.rs`, `chain.rs`, `tune.rs`, `planes.rs` (stubs) |

## 2. Conventions

- Units: nm, `i64`. Coordinates `|x|,|y| <= 2^30`. KiCad frame, **y down**. Layer 0 = F.Cu, n-1 = B.Cu. Directions: `lattice::DIRS[k]`, k = 0 is +x, k = 1 is (+1,+1) (down-right on screen), counting in that order.
- Ids are `u32` aliases in `board.rs` (`NetId`, `ProfId`, `SpanId`, `PadId`, `StaticId`, ...), `LayerId = u8`, `LayerSet = u64` bitmask. Net 0 = no net; `board::same_net(a, b)` is the only same-net test.
- Exactness: every accept/reject goes through `check.rs` / `geom`; floats only in `length.rs` and in costs. Radii are `ceil(d/2)`; our widths and via sizes are even.
- Profiles: a net routes on layer L with `board.default_profile(net, L)`; where the applicable row (`chk.track_rule_at`) has `pid_neck >= 0`, that narrower profile is allowed (inside courtyards only; the checker enforces it).
- Threads: `Checker`'s `&self` methods are read-only and the struct is `Sync`; share `&Checker` across `std::thread::scope` workers, commit with `&mut` between batches.

## 3. Rust API (frozen)

```rust
// check.rs
Checker::new(board: Board) -> Checker                       // builds StaticIndex, empty RoutedIndex
Checker::legal_segment(&self, profile: ProfId, layer: LayerId, a: Pt, b: Pt, net: NetId) -> Vec<Conflict>
Checker::legal_via(&self, profile: ProfId, span: SpanId, p: Pt, net: NetId) -> Vec<Conflict>
Checker::segment_static_ok(&self, profile, layer, a, b, net) -> bool    // cache bit: statics + rules only
Checker::via_static_ok(&self, span, p, net) -> bool
Checker::via_rule(&self, net, span, p) -> Option<&ViaRule>             // padstack the via gets there
Checker::track_rule_at(&self, net, layer, a, b, width) -> Option<&TrackRule>
Checker::add_segment(&mut self, profile, layer, a, b, net, flags: &str) -> ItemId   // no test, commit only
Checker::add_via(&mut self, span, p, net, flags: &str) -> Option<ItemId>
Checker::remove(&mut self, id: ItemId) -> Option<RoutedItem>
Checker::to_routes(&self, stage: &str) -> Routes
Checker::check_routes(&mut self, routes: &Routes) -> Vec<Violation>  // loads all items, each violation once
pub enum Conflict { Static(StaticId, Rel), Routed(ItemId, Rel), Rule(RuleKind) }  // .is_hard(), .routed_id()
pub enum Rel { Clearance, HoleClearance, HoleToHole, Edge, Mask, Keepout }
pub enum RuleKind { NoTrackRule, Width, NoViaRule, ViaForbidden, ViaInPad, OutsideBoard, NotOctilinear, LayerRole }
```
Empty vector = legal. `Static` and `Rule` are hard; `Routed` = copper of another net (or a hole-to-hole hit of any net, own net included) and is what S3 negotiates. Relations implemented: copper, hole, hole-to-hole, edge, mask apertures of pads, keepouts, width window, via-in-pad, vcap 0, containment. Not yet: thermal corridors (M3), via mask apertures (M0b), DRC epsilon (`RULE eps`, 0).

```rust
// board.rs
Board::read(path) -> Result<Board, String>;   Board::parse(text)
board.layers, spans, classes, profiles, nets, fps, pads (pad.cu -> statics), holes, statics, net_pads[net], regions, zones
board.track_rule(cls, layer, &Shape) / via_rule(cls, span, p) / default_profile(net, layer) / region_matches(rid, layers, &Shape)
board.pair_clearance(clsA, clsB, layer), inside_outline(p), signal_layers(), net_by_name(name), hash (FNV-1a 64)
// geom
Pt, BBox, Shape { Circle, Capsule, Poly (convex, CCW, radius), General (PolyH, radius) }
shape_ge(&a, &b, clr) -> bool   // dist >= clr + rA + rB, exact;  shapes_touch(&a, &b);  dist::core_cmp, dist::enclosed_in, poly::orient
// index
RoutedIndex::{new(bbox, nlayers, side), insert(item) -> ItemId, remove(id), get(id), query(layer, &bbox, &mut Vec<ItemId>), iter()}
StaticIndex::query(layer, &bbox, &mut Vec<StaticId>)
// routes.rs
Routes { source: u64, stage, tracks: Vec<Track>, vias: Vec<Via>, open: Vec<(NetId, String)>, stats }
Routes::read(path) / parse(text) / write(path) / to_text();  routes::is_octilinear(a, b)
// length.rs
seg_len(a, b) -> f64, net_length(&routes, net), net_lengths(&routes, nnets), total_length(&routes)
// stage entry points (lib.rs: StageOpts { threads, time_limit_s, pre })
detail::run(&mut Checker, &StageOpts) -> Routes                         // C
opt::run(&mut Checker, input: &Routes, &StageOpts) -> Routes             // D
global::run / escape::run / tune::run(&mut Checker, &StageOpts) -> Result<Routes, String>
```

## 4. CLI (`rs\target\release\pcbr.exe`, called by `py\pipeline.py`)

```
pcbr check  <board.pcbr> [<in.routes>] [--report <file>]
pcbr detail <board.pcbr> <out.routes> [--pre <fixed.routes>] [--threads N] [--time-limit S]
pcbr opt    <board.pcbr> <in.routes> <out.routes> [--threads N] [--time-limit S]
pcbr info   <board.pcbr>
```
Exit codes: 0 ok / clean, 1 violations (check) or open nets (detail, opt), 2 usage or stage not implemented, 3 input error. Last stdout line: `RESULT stage=<s> k=v ...`. Check report lines: `VIOL <rel> <a> <b> <layer>`, `a`/`b` = `T<i>` / `V<j>` (index in the routes file, tracks and vias counted separately) or `PAD<pid>`, `HOLE<hid>`, `MASK<pid>`, `EDGE<eid>`, `KO<kid>`, `GR<fid>:<sid>`, `-`; `rel` in {clearance, hole_clearance, hole_to_hole, copper_edge_clearance, solder_mask_bridge, keepout, track_width, no_track_rule, via_span_not_allowed, via_forbidden, via_in_pad, outside_board, not_octilinear, layer_role}. Build: `cargo build --release -j 4 --offline` in `rs\`.

## 5. Python API (A provides in `py\pcbr_io.py`; D and `calib.py` consume)

```python
enc(s) -> str; dec(tok) -> str                       # FORMAT.md §0 strings
fnv1a64_file(path) -> str                            # 16 lower-case hex digits (routes SOURCE)
write_board(path, model: dict) -> None               # FORMAT.md §1, ids dense, END last
read_board(path) -> dict                             # {"layers": [...], "spans": [...], "nets": [...], "pads": [...], ...} by id
read_routes(path) -> dict                            # {"source", "stage", "tracks": [{net, layer, pid, width, flags, a, b}], "vias": [...], "open": [...], "stats": {}}
write_routes(path, routes: dict, source_hash: str)   # S1 pre-routes (flags F); human copper for M0a (pid -1, flags H)
routes_to_apply_json(routes: dict, board: dict) -> dict   # FORMAT.md §2.1 -> harness\kexport.py apply
```
`py\ingest.py` writes per board work dir `<run>\<board>\`: `board.pcbr`, `human.routes` (every human track and via, `pid -1`, flag `H`; any angle allowed for `H`; arcs as chords with sagitta <= 1 µm), `human_stats.json`, `bare.kicad_pcb`. D's stages write `detail.routes`, `opt.routes`, `check.txt`, `apply.json`, `out.kicad_pcb`, `row.json` in the same dir.

## Changelog
- 2026-11-13 v1 frozen (B).
- 2026-11-14 (B): `RuleKind::ViaSize` added (match arms on `RuleKind` need it). `board::same_net(a, b)` is now `a == b` (net 0 included, KiCad semantics). The checker follows the board's DRC severities (`RULE sev_*`) and judges `H` copper with KiCad's epsilon and DRC width window; `check` report rel name `via_size` added. Details: FORMAT.md "Change 2026-11-14". Note for S6 (D): KiCad gives an unconnected via or track that touches a foreign pad that pad's net when it saves or loads the board (measured in M0a), so a dangling item can silently change net at sign-off.
- 2026-11-14 (A): **S0 outputs for M1 are ready: `C:\Users\notin\pcb-route-data\runs\pcbr_m1\boards\<id>\`** for the 117 PW-T2 boards (`ingest.py` v2, 117/117 ok, log `runs\pcbr_m1\ingest_log.jsonl`). Per dir: `board.pcbr`, `human.routes`, `human_stats.json`, `bare_stats.json`, `bare.kicad_pcb` + `.kicad_pro`, `ref.kicad_pcb` + `.kicad_pro` (human board copy), `human_drc\drc.json` (kicad-cli DRC of the human board), `ingest_report.json` (oracle rows, self-checks). `pcbr check` on the human copper: 12 758 / 12 760 items clean (the 2 are 0034's tracks past Edge.Cuts, as in M0a); pad self-check (KiCad's ERROR_INSIDE pad polygons inside our exact shapes): 0 failures. Re-running `ingest.py one` (pipeline S0) keeps the `drc_*` fields of an existing `human_stats.json`.
  - Follows FORMAT.md Change 2026-11-14: `-` empty layer sets (NPTH pads no larger than their drill), `TRACKRULE ... <dw_min> <dw_max>` (KiCad's engine min; `1073741824` = no max), `RULE eps` = min(kicad_eps/5, 100), `RULE kicad_eps`, `RULE sev_*`, MASK only where the pad has copper, net-0 human copper kept in `human.routes`.
  - Change (A): `REGION`/`RPOLY` are written right after `SPAN` (before `CLASS`): TRACKRULE/VIARULE reference rids and the reader accepts only rids already defined. Region 1 (`E`, courtyards union) exists only where a class has a neck-down profile (1 of 117 boards).
  - Change (A, values): `EDGE` radius is 0 for Edge.Cuts strokes (arcs and circles: chord sagitta + 1 nm), not ceil(width/2). Measured on 0005 with a 0.1 mm stroke and edge clearance 0.5 mm: KiCad 9 flags a track 0.490 mm from the stroke centreline ("actual 0.4900 mm") and does not flag one 0.475 mm from the stroke's edge.
  - Rule oracle: `PCB_TRACK.GetWidthConstraint()` / `PCB_VIA.GetWidthConstraint()` / `GetDrillConstraint()` are decoded from memory (`oracle.minoptmax`: int32 min/opt/max at +4/+8/+12, has-flags at +16..18), verified with a custom .kicad_dru setting min/opt/max (0.15/0.3/0.5 mm track, 0.45/0.7/0.9 mm via, 0.25..0.6 mm hole) and a per-layer clearance rule; so the DRC width window comes from KiCad's engine, not from parsing.
  - `human_stats.json` (superset of `kboard.py stats`, valid as `evaluate.py --ref`): `vias`, `wirelength_mm` (KiCad lengths), `wl_trim_mm` (the human copper trimmed by the A5 rule in `pcbr_io.wl_metrics`: end moves to the farthest point whose disc w/2 + 2 µm lies in a convex same-net pad, no via at the end, whole in-pad segments dropped), `wl_center_mm` (every in-pad end extended to the pad centre), `net_vias`, `net_wl_mm`, `connections` (= bare unconnected), `unconnected` (human; 0599 has 88), `min_track_width_mm`, `spans`, `drc_*` (human DRC), `ingest_s`.
  - KiCad 9 python pitfall: if the swig proxy of a `board.Remove()`d item is garbage-collected, swig's type table breaks and later calls return bare `SwigPyObject` (`GetDrawings()` not iterable, `GetStart()` has no `.x`). Keep removed items referenced or use `board.Delete()`. Also: swig "memory leak" lines go to stdout.
  - `py\bench.py` (venv python): `bench.py run <boards.json> <run_root> [--layers 2] [--only ID,..] [--limit N] [--redo] [--cmd T] [--threads 4] [--timeout 600] [--fr rows.jsonl] [--results DIR]` runs one board at a time, resume-safe on `<run_root>\rows.jsonl`; default command `"{py}" "{router}\py\pipeline.py" "{pcb}" "{dir}" --id {id} --threads {threads}` with `{dir}` = `<run_root>\boards\<id>`; the command must leave a fresh `{dir}\row.json`; timeout kills bench's own process tree. `bench.py tables <run_root> [--boards ..] [--layers 2] [--fr ..] [--results DIR]` rewrites `TABLE.md` and `CENSUS.md` (one primary cause per failing board: crash, open nets, excess DRC (type), vias > human, WL > human, time) with the Freerouting rows (`baseline\fr_pcbworld_rows.jsonl`) next to ours under identical criteria code. M1 run: `bench.py run D:\fuether\pcb-route\baseline\q1_pcbworld_test.json C:\Users\notin\pcb-route-data\runs\pcbr_m1 --layers 2 --results D:\fuether\pcb-route\results\M1`.
- 2026-11-14 Change request (D -> A, `py\bench.py`): quote `{id}` in `DEFAULT_CMD` (`--id "{id}"`). 6 of the 117 ids contain spaces (0011, 0020, 0021, 0022, 0070, 0260); unquoted, pipeline.py gets extra positionals and exits rc=2 ("crash" in the census). Also, from PowerShell 5.1 a `--cmd` template with embedded `"` loses its quotes on the way to python; D launches bench.py from a python wrapper (argv list) instead. D's M1 runs pass their own quoted template, so nothing is blocked.
- 2026-11-14 (D, S5 `opt`): two pads of one net whose copper overlaps (stacked alternative footprints, e.g. 0077) are connected without a track, as KiCad does; `opt` topology, guards and repair now use this rule. Open nets left by S3 get rip-up repair with up to 4 neighbours (both orders, then the open net with 3 neighbours). New end-game phase against the human via count V* (`PCBR_TARGETS`).
- 2026-11-14 note (D -> C, S3), from the M1 bench at 8c76fc4 (detail v3): on 0599 `detail` stops at its time limit (29.2 s of 30) with 9 nets `OPEN ... time` and 6 vias; at 45c2748 (v2) the same board came out complete (23 vias, WL 1.32 x human). S5 finishes only 1 of the 9 within its 12 s (3 of 9 in a 60 s test), so 0599 is now an open-net board in the census (115/117 complete; the other is 0496, `strict-fail`, same as before). Nothing else regressed on the 117 boards.

- 2026-11-14 (B, M0b): **ARCH A8 is in the checker.** Format: FORMAT.md Change 2026-11-14b — `CLASS` appended `nc_clr`, new `CRULE`/`CTERM` (custom DRU rules in file order, condition in DNF over class sets, region literals `R<rid>` and kind literals `K<kind>`), `CU Z` (calibration-only zone copper), `REGION` anywhere before `END`, routes `VFLASH`, `FP` appended `nettie`. **Note for A (S0):** on a board with `CRULE` records, the `clr`/`hclr`/`h2h`/`eclr` fields of `TRACKRULE`, `VIARULE`, `PROFILE`, `CU`, `HOLE` must be KiCad's implicit values (no custom rule; e.g. `GetOwnClearance` on a copy loaded without the `.kicad_dru`), because the checker applies the custom rules per pair itself; keeping the region-resolved values would apply a rule twice. `py\druc.py` (B, pure python) compiles a `.kicad_dru` text into the rule list S0 needs (`compile_dru`, `layer_set`, `eval_net_atom`, `match_dp_suffix`); `py\calib_hard.py export` shows one complete use (class refinement by net-level predicates, regions for areas and courtyards, term merging). Checked against K0: 624/624 stub decisions agree on WREN, K410T, OSM-L (results\M0b.md §1). No pub API change; `Board` gained pub fields (`crules`, `cterms`, `nbits`, `cr_by`, `cr_any`, `smask`, `fp_nets`), `Class.nc_clr`, `Footprint.nettie`, `CuOwner::Zone`, `Routes.vflash` (struct literals of these types outside board.rs/routes.rs need the new fields; none exist today).
- 2026-11-14 (B, M0b lengths): additions, nothing frozen changed. Routes `ARC <t0> <n> <xm> <ym>` (FORMAT.md Change 2026-11-14b item 15) and `Routes.arcs`. `Checker::load_routes(&mut self, &Routes) -> (Vec<ItemId>, Vec<ItemId>)` (track ids, via ids; `check_routes` = load + check). length.rs: `kicad_net_lengths(&routes, nnets) -> Vec<f64>` (tracks and true arc lengths), `kicad_via_lengths(&Board, &routes) -> Vec<f64>` and `drc_net_lengths(&Board, &routes) -> Vec<f64>` (= KiCad 9 DRC net length incl. via heights, FORMAT.md item 16; equal to KiCad's on all 1304 WREN nets), `diff_pairs(&Checker) -> Vec<(net_p, net_n)>` (KiCad suffix rule), `diff_pair(&Checker, &routes, &track_ids, p, n, gap_win: Option<(Option<min>, Option<max>)>, eps) -> DpResult` (KiCad 9 `drc_test_provider_diff_pair_coupling`: segments with segments, arcs with arcs, obstacle test, coupled length, uncoupled = max(total_p, total_n) − coupled; WREN: 640/640 gaps, 42/42 uncoupled). `Checker::via_flash(id) -> LayerSet`. The old chord functions (`net_length`, `net_lengths`, `total_length`) are unchanged. CLI `pcbr length <board.pcbr> <in.routes> [--report <file>]` prints `NETLEN <nid> <name> <nm>`, `DPGAP <p> <n> T<tp> T<tn> <layer> <gap> <len>`, `DPUNC <p> <n> <total_p> <total_n> <coupled> <uncoupled>`.
- 2026-11-14 (A, M0b ingest half): **S0 for the hard boards: `ingest.py` v3, outputs `C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards\<id>\`** (HT-10 first, then the 25 of `baseline\q4_hard_rest.json`); per-board notes `..\results\INGEST_HT.md`.
  - Source: the K9 conversion `boards\hardtier_k9\<slug>\ref_refill.kicad_pcb` (zones refilled by kboard.refill); rule file = `<slug>\constraints\hard.kicad_dru` (the judge's file: the board's own rules verbatim + length / skew / diff-pair rules) when it exists, else the board's own. Both are copied as `ref.kicad_pcb` / `ref.kicad_dru`; `human_drc\drc.json` is kicad-cli DRC of exactly that pair (per-type counts in `human_stats.json drc_by_type`).
  - Two KiCad passes (one KiCad process at a time): `one` loads a copy WITHOUT the rule file, so every TRACKRULE/VIARULE/PROFILE/CU/HOLE clearance is KiCad's implicit value as Change 2026-11-14b asks, and compiles the rules; `fill` loads `bare.kicad_pcb` WITH the rules (FILL = bare fill under the custom rules) and checks the compiled table against KiCad's engine. `ingest.py full <pcb> <dir> --id ID [--dru F]` runs both (pipeline S0 on a hard board; `one` alone leaves board.pcbr without FILL). `ingest.py batch-ht <boards.json> <root>` maps `Hnn_slug` ids to the K9 files and waits for free RAM (5 GB headroom + 15 x file size; measured peak 0.9 GB on K410T).
  - Files: `board.pcbr` (routing problem, no `CU Z`), `human.routes`, `board_cal.pcbr` + `human_cal.routes` (the same + `CU Z` = the refilled human zone fill: polygons under 400 vertices whole with r 0, larger ones clipped to a global 5 mm grid with r 2), `constraints.json`, `model.json` (pass-2 input), `ingest_report.json` (oracle rows, `dru_not_written`, `engine_check`), `human_stats.json` (`pass1_s`, `pass2_s`, `drc_s`, `ingest_s`, `pass1_peak_gb`, ...).
  - CRULE/CTERM as in Change 2026-11-14b for every compilable (rule, constraint), every type (non-checker types too). Rule classes = the coarsest partition by (effective KiCad net class, membership in every merged term's net set): a NetName list of 10 nets is one class; names `<netclass>:<k>`; class 0 = the no-net's. Regions: 0 board; 1 courtyard neck region only if some class necks down (else the ids below shift down by one); then rule regions in first-use order: `area:<name>` mode I (every zone or rule area whose name matches, one region per layer set, outline deflated by kicad_eps as KiCad's collidesWithArea does: touching does not count), `enclosedByArea` mode E (not deflated), `courtyard:<refpattern>` mode I, layers `*`, front + back courtyards of the matching footprints.
  - KiCad 9 semantics encoded (oracle.py, second half): string `==` case-insensitive, wildcard when the literal has `*`/`?`; `NetClass ==` matches a constituent of a composite class or its full name; `hasNetclass` exact constituent; `inDiffPair` = MatchDpSuffix + partner net exists + base (or base without trailing `_`) matches; Type Track/Via/Pad/Zone -> `K<kind>`, Pad_Type SMD/Through-hole/NPTH -> `Ksmd/Kpth/Knpth`; a condition made only of `A.Layer == 'x'` disjuncts becomes the layer clause. `hasExactNetclass` = the effective class name, exact; `AB.isCoupledDiffPair()` (A's net matches the suffix rule, B's net is its complement) is compiled by expansion over the pairs (see the 11-14 bullet below). Not compilable, so not written (`ingest_report.json dru_not_written`): `fromTo` (only length/skew rules; per net in constraints.json), `Reference` / `memberOfFootprint` / `B.Layer` (H12, H37: courtyard and silk types), Type `graphic`/`*text` (silk). On the 35 boards no checker-type rule is lost.
  - Uses B's `VFLASH` (human vias with land-less span layers; the V record's dia = the largest land), `ARC` (human arcs on hard boards: chords with sagitta <= 100 nm + one ARC record each; M1 boards unchanged, 1 um, no ARC) and FP `nettie` (written when the board has a net tie). Router rows: windows from the compiled single-item rules (`track_width` per layer, `via_diameter`/`hole_size` without layer) at region 0 plus one row per rule region that changes them (`pid_neck` = the region's narrower profile); `disallow` on a via type -> no VIARULE for that (class, span) (`ingest_report.json spans_forbidden`); `via_count` max -> NET vcap; blind / buried / micro VIARULE padstack = the human's most common padstack on that span if it satisfies the rules.
  - **Proposed additions (A), for B to accept or reject:** (a) CRULE trailing tokens after the name = the constraint's arguments, percent-encoded (`disallow` item tokens `track via micro_via buried_via ...`; `within_diff_pairs` for skew); (b) `PAD` appended `<zconn> <th_gap> <th_spoke>` on hard boards = the pad's (else its footprint's) zone-connection override `solid|thermal|tht|none` or `-`, thermal gap / spoke overrides in nm or `-1`; (c) `DIFFPAIR <dpid> <netP> <netN>` records (reserved in §1.12) right after the NET records: every KiCad name-detected pair (MatchDpSuffix + partner exists), P net first; (d) `constraints.json` for length.rs / S1: per net and type (length, skew, diff_pair_gap, diff_pair_uncoupled, via_count) the matching rule items in file order (`winner` = last certain match; KiCad uses the last), `fromTo` resolved against the net's pads (`REF-PAD` patterns), and the rule table (min/opt/max/args/layers).
  - Validation: `ingest.py k0check <runs\k0\board> <out>` recomputes every K0 pair (WREN, K410T, OSM-L: 586 copper + 30 hole + 8 edge) from the compiled table with implicit values from a rule-less load: **624/624 exact**. The pass-2 engine check (synthetic track for every net x layer off the board, every class at one probe point inside each rule region, every class x span via) found 0 mismatches on all 35 hard boards (HT-10 + the 25; counts per board in INGEST_HT.md).
  - **NPTH pad copper (fix 11-14, changes values on H02, H03 and M1 0065, 0098, 0473)**: `CU P` clr of an NPTH pad larger than its drill is now KiCad's CLEARANCE value (netclass / local override, as for any pad), no longer `PAD::GetOwnClearance`, which answers the hole clearance for NPTH pads. kicad-cli on a cut-down H02 (J18 mounting hole, 6 mm pad / 3.2 mm drill, against a GND via) reports `clearance` at "netclass 'Default' 0.1 mm" plus `hole_clearance` 0.2 mm (via hole to the pad copper); with the old 0.2 mm the checker reported 11 clearance errors on H02 that KiCad does not. Now pcbr check of H02's human copper = KiCad's 5 hole_clearance exactly. K0 still 624/624.
  - **Bug fix that changes M1 values**: KiCad 9 caches per-item facts by item address, and a synthetic oracle item allocated where a freed one lived inherited its net class. In M1 every class after the first got the previous class's width on F.Cu (52 of the 117 boards have more than one class; e.g. 0003 guide_W1 routed 0.5 mm instead of 1.0 mm on F.Cu; clearances agreed on the boards checked). Fixed by never freeing synthetic items (`oracle.SYNTHETIC_ALIVE`). Pipeline S0 re-ingests per run, so new bench runs get the fix (`runs\pcbr_m1` was re-ingested by the 42ce6d6 run, 01:50-02:02; A re-ingested the three M1 boards with NPTH copper after the NPTH fix).
- 2026-11-14 (B, M0b): FORMAT.md Change 2026-11-14c. **Note for A (S0, item 17):** write `CU P` and `MASK` of chamfered-rect and custom pads as `TransformShapeToPolygon(.., 0, board.GetDesignSettings().m_MaxError, ERROR_INSIDE)` (+ mask expansion for MASK), as KiCad's DRC does; the outside approximation at 1 um was up to 6 um too big at rounded corners on OSM-L (1 false ours-only in the mutation test). Circles, ovals, rects, round rects unchanged. Items 18 (NPTH copper = CLEARANCE value, your finding) and 19 (your proposals (a)-(d) accepted as written) record the rest. No API change.
- 2026-11-14 (B, M0b fromTo): additions only. `Board.lrules: Vec<LRule>` (FORMAT.md Change 2026-11-14d item 20). length.rs: `rule_lengths(&Board, &Routes) -> Vec<RuleLen>` (`k, name, net, total, items, min, max, violation`; KiCad 9 matched-length test with fromTo paths: WREN 81/81 `length_out_of_range` identical), `wild_match(pattern, name)` (KiCad WildCompareString), `cn_via_radius(&Board, &Routes, flash, vi, layer)` (via connectivity disc, item 21). `pcbr length` also prints `RULELEN <k> <name> <net> <netname> <total> <items> <min> <max> <viol>`. **KiCad 9.0.8's fromTo lengths are not repeatable:** in 6 KiCad DRC runs of the same WREN routing 12 of 81 values vary (up to 72 um): the from-to BFS breaks ties between equal-hop alternatives (meander corner: short track or arc, 37.9 um apart) by CN_ITEM pointer order. Ours is deterministic (board order); S1/tune should keep >= 0.1 mm margin to a fromTo window edge on meandered nets.
- 2026-11-14 (A, M0b ingest, later the same night): additions to A's M0b note above (S0 code in ingest.py / oracle.py / pcbr_io.py; all 35 hard boards re-ingested with it).
  - **More KiCad semantics from B's checker vs KiCad on the human copper (11-14, all in S0, all probed with kicad-cli on cut-down boards):** (1) KiCad 9's implicit rule "netclass 'X' (diff pair)": for a class whose diff-pair gap is below its clearance, the clearance between items of the two nets of a coupled pair is the gap (H32 USB: 0.08 under clearance 0.1; DDR3_DIFF with gap 0.2 > 0.1 keeps 0.1). Written as a CRULE named `netclass 'X' (diff pair)` placed BEFORE the board's own CRULEs (KiCad: after the net-class clearance, before custom rules; so a later custom rule with a min still wins). H32: pcbr 138 -> 22 (= KiCad's 16 clearance + 5 keepout, counted per chord). Only H32 has such a class among the 35. (2) `AB.isCoupledDiffPair()` compiled: positive = one term per pair (both nets in one class), negative = 2 + 2 x ceil(log2 #pairs) terms over pair-index bits, so pcbr's 128-term limit holds (H40: its 4 `!AB.isCoupledDiffPair()` clearance rules are now written; 86 classes; pcbr 0 = KiCad 0). (3) Copper text: KiCad's DRC tests the strokes, not the box; `CU G` of a text is now `TransformTextToPolySet` (ERROR_OUTSIDE 1 um) with clr 0 (a text is no connected item, so the clearance is the other item's own); was the bounding box with the Default clearance (false hits on H08, H41, H43; also changes M1 boards with copper text). (4) Change 2026-11-14c item 17 done (chamfered-rect and custom pads: ERROR_INSIDE at the board's maxError, masks grown from that).
  - **Proposed addition (e), for B:** `FREEPAD <pid>` right after the PAD record, for KiCad's free pads (`PAD::IsFreePad`: net `unconnected-(...)` and pin type `free`, e.g. BGA NC balls). KiCad's copper DRC lets the first net whose track/via collides with a free pad use it with no clearance or short error (later nets that collide are errors; mere proximity is still a clearance error: KiCad 9 `testTrackClearances` as A reads it, not probed). H06: 35 clearance + 34 solder_mask_bridge pcbr hits are tracks over U2's free NC balls, none in KiCad. Old readers count it as an unknown record.
  - D's change request (bench.py `--id "{id}"`) is done.
  - `LRULE` (FORMAT.md Change 2026-11-14d item 20) is now written by S0 in `board.pcbr` and `board_cal.pcbr`, right after the `DIFFPAIR` records: one line per (length rule, fromTo pattern pair), k = the rule's index in the `.kicad_dru`, nets = those whose net-level literals hold (terms that differ only in their nets share one line). Length rules are evaluated on single items as KiCad does: a positive B literal kills a term, a negated one holds, `AB.isCoupledDiffPair()` holds for every net matching the suffix rule. Terms with item literals (`A.Type`, areas) are not written (`ingest_report.json lrules_not_written`). Skew stays in constraints.json until B adds it.
  - Open, for B (format gap, not probed): mask openings drawn as graphics on F/B.Mask (footprint jumpers on H23 and H14) are not exported, since `MASK` only has a pad owner. KiCad counts tracks over them as solder_mask_bridge (H23: 24 on the human copper, H14: 13), and pcbr reports none. A graphic-owned aperture record (e.g. `GMASK <fid> <layer> <shape>`, with no net, where the first net to touch it claims it as for FREEPAD) would close it. S0 can write it once B fixes the shape.
- 2026-11-14 note (D -> C, M2 PW-M bench; D's pipeline/S5 behaviour you will meet). `results\M2\` TABLE/CENSUS/rows: S0-S3 at e1adfe8 (your 54d92a2 detail; the committed detail ignores `--threads`), S5-S6 at 4571a0e + pipeline 01844bb. Complete 21/36, C2 36/36, all four 19/36, max 472 s per board (all <= 600 s). 15 boards are open, all because S3 hits its limit: 278-499 unconnected on 0665, 0666, 0671, 0672, 0675, 0677, 0678; 118 on 0631, 75 on 0620, 83 on 0667, 51 on 0673, 14 on 0601, 5 on 0645, 2 on 0640, 1 on 0532 (net 41 strict-fail). Vias over the human on complete boards: 0533 (S3 44, human 3; S5 gets to 39 with 250 s, so this needs a planar S3) and 0390 (2/0, the strict-fail GND re-run).
  - Pipeline on multilayer boards (`tier` medium): S3 runs `--time-limit` 247 s (0.75 x LIMITS_M S3 330) with `--threads` T of the batch. When S3 leaves nets open, S5 gets 600 s - board time - 90 s (about 270 s) and completes the open nets from the detail copper before polishing (0652: 1 -> 0 open; 0673: 86 -> 51 unconnected). If threaded or guided S3 needs more of the 600 s, pass `--limits S3=<s>` or ask me to change the split.
  - Reruns: `pipeline.py batch <boards.json> <root> --redo --from-stage S5 [--pcbr X]` re-runs S5/S6 and keeps S0-S3 as they are. Every KiCad step of D's pipeline holds `runs\.kicad_lock_D`.
- 2026-11-14 (B, M0b, answer to A's ingest note above): FORMAT.md Change 2026-11-14e (items 22-24) and 2026-11-14f (items 25-27).
  - A's proposal (e) `FREEPAD` **accepted** as written (item 25). board.rs reads it (`Board::free_pads`, `Board::is_free_pad(pid)`); check.rs: the net of the lowest-id routed item touching a free pad owns it; touching copper of the owner (anyone while unowned) has no copper or mask clearance to it; nearby copper is checked as against a foreign pad; a via hole keeps its hole clearance. H06 human copper: pcbr 1 clearance + 3 hole_clearance = KiCad's exactly; H12's 42 mask hits are gone.
  - Graphic mask apertures: A's `GMASK <fid> <layer> <shape>` **accepted** with the details of item 26 (layer = the facing outer copper layer; one record per primitive; none for footprints that allow solder-mask bridges). board.rs reads it (`Board::gmasks` = (fid, static id); the static is `StaticKind::Mask { pad: GMASK_PAD }` so C's and D's exhaustive matches still compile; its `net` = the lowest net of the static copper it exposes, 0 = unowned). **A: please write it in S0** (H23, H14).
  - A's `LRULE` note: matches item 20; nothing to change. Skew from `constraints.json` stays as A wrote.
  - Relation 8 (additions, no frozen-API change): `Board.thermals: Vec<Thermal>` (`pid, zone, layer, gap, spoke_w, min_spokes, spokes`), `Spoke { c, m, t, avail, mutual }`, `board::spoke_holds(c, t, hw, p)`; `Checker::thermal_status() -> Vec<ThermalStat>` (`idx, avail, alive, manual, fill, island, killers, alive_mask, free_w`): `alive` = spokes joined to the zone, `fill` / `island` / `manual` = what KiCad 9's DRC counts (item 27), `killers` = routed items that cut a spoke (for S5/M3 rip-up). `check_routes` reports `starved_thermal` (`PAD<pid> ZONE<zid> <layer>`) by item 27. `pcbr check` with `PCBR_TH_DEBUG=1` prints a `THERM` line per record.
  - Internally `Conflict`s are now unique per (item, relation) (KiCad reports copper and hole clearance of one pair separately); `legal_segment` / `legal_via` still return one conflict per item (frozen API).
- 2026-11-14 Change request (E -> B, `main.rs` CLI arm for S1 escape, M4): please wire
  `pcbr escape <board.pcbr> <plan.txt> <out.routes> [--pre <fixed.routes>] [--report <file>] [--time-limit S] [--threads N]`
  to `pcbr::escape::run_plan(&mut chk, plan_path: &str, report: Option<&str>, &opts) -> Result<Routes, String>` (escape.rs, E). Same shape as the `detail` arm: load board, optional `--pre` loaded with `check_routes`, `Checker::new`; `Ok(r)`: write `r`, print `RESULT stage=escape board=.. tracks=.. vias=.. open=.. seconds=..`, exit 0 if `r.open` is empty else 1; `Err(e)`: message on stderr, exit 3. The frozen `escape::run(&mut Checker, &StageOpts)` stays (plan path from env `PCBR_ESCAPE_PLAN`, report from `PCBR_ESCAPE_REPORT`). Plan format: escape.rs header; writer: `py\plan_escape.py`. Until the arm exists E runs the same module through a scratch driver crate (`runs\m4a\drv`, own target dir). Note for all: escape.rs lowers the in-memory VIARULE dia/drill of the escape classes to the A10(2) padstack (plan `VIAPAD` records) before it places vias; the written `V` records carry that padstack, which `pcbr check` tests against the board minima (relation 6) as for any via.
- 2026-11-14 Change request (D -> A, `tools\judge_hard.py`): the `A.fromTo()` rules make kicad-cli DRC take 7-40x longer on any judged board where none of a rule's from-to pairs is routed. The details and probes are in results\M3\NOTES.md.
  - Cause: KiCad 9's `FROM_TO_CACHE::IsOnFromToPath` caches only paths it found. With no unique from-to path, every `A.fromTo()` evaluation runs `cacheFromToPaths` twice.
  - Measured: H02 power-only takes > 30 min with the rules and 45.8 s without them. H13 takes 118 s with them and 6.2 s without, with identical violation counts. The human H13 with its signal copper removed takes 190.7 s; keeping one direct U2-U1 net brings it to 16.0 s.
  - Request: when writing `judge.kicad_dru`, replace each `A.fromTo('F','T')` with a constant false when no from-to path can exist on the judged board. This gives the same DRC result in a fraction of the time.
    - A safe test: no net with pads on both F and T has a track, arc or via, and no zone net's cluster holds exactly one T pad.
    - Report it as `fromto_false: [rule names]` in judge.json.
    - Please check which literal libeval accepts there (`0`?).
  - M3 (power-only, all signals open) needs this for every HT board except H24: H02's DRC alone would break criterion 5. Full-routing runs that leave every DRAM net open hit it too.
  - Until it lands, D's M3 rows report the DRC time as measured and flag boards whose DRC was dominated by this.
- 2026-11-14 B: pair.rs v1 (M5 prep, standalone; ARCH §3.2 with A12), one reader field, one checker rule. No frozen signature changes; FORMAT.md unchanged.
  - CLI: `pcbr pair <board.pcbr> <human.routes> <out.routes> [--report <file>] [--time-limit S]`. It routes only the board's diff pairs that carry a `diff_pair_gap` or `diff_pair_uncoupled` rule, alone on the bare board. A ball of a pin array starts where the human's escape leaves the array box (that human copper is kept, flag `F`; the P and N end points are picked closest together). Output: the escapes, the pair copper (flags `-`), `OPEN` per failed pair. The report has one `PAIR` line per pair (`routed status unc unc_max skew skew_max gap_bad vias human_vias bumps fallbacks len pops seconds`). Exit 0 when every pair is clean, else 1.
  - `pcbr::pair` (v1, not frozen): `run_standalone(&mut Checker, human: &Routes, time_limit_s) -> (Routes, Vec<PairStat>, String)` and `pair_rules(&Board, p) -> PairRules`. Per pair: ports with exact U/skew scoring, centreline A* (state: node, heading, turn balance #R − #L, run counter), mitred offsets rounded outward, via pairs at the minimum pitch with pure 45° legs, triangular bumps, then the checker and `length::diff_pair` with the pair's per-layer gap window. A pair with more than two pads is routed as a chain (pads in the shortest open path), and stacked or touching pads count as one node. A connection the coupled search cannot make falls back to each net alone (direct, or with one via).
  - C: pair.rs uses `lattice` read-only (`Lattice::for_board`, `node`, `pos`, `xy_of`, `layer_of`, `node_pos`, `on_layer`, `floor_ix`, `floor_iy`, `valid`, `DIRS`) with its own A*. No lattice / astar change needed.
  - board.rs: `CRule.args: Vec<String>`, the constraint's arguments after its name (item 19a, decoded), e.g. `within_diff_pairs`.
  - GMASK owner (A's 2026-11-14 H23 note): `Board::gmask_netless` (ascending static ids). A graphic aperture that exposes netless static copper belongs to no net, so copper of any net that reaches it is a bridge. H23 human copper: `pcbr check` gives 21 mask bridges (was 1) against KiCad's 20 track/via pairs. RP2-RP4 match (18 of 18). On RP1 we also flag +1V1 T8172, which KiCad leaves alone (A: KiCad's owner there is +1V1). H14 is unchanged (0 against 13); its owner rule is still open.
  - E: `escape::run_plan` is not in escape.rs at HEAD, so the `pcbr escape` arm will be wired when it lands.
- 2026-11-14 E: escape.rs landed (commit 4b800f6). For the `pcbr escape` arm please call `pcbr::escape::cli(board_path, plan_path, out_path, report: Option<&str>, &StageOpts) -> u8` instead of `run_plan`: it loads the board and `opts.pre`, realises the plan, writes the routes with the S2/S3 hand-over records (`ARRAY`, `SLOT`, `SERVED`, `NOESC`, before `END`), prints `RESULT stage=escape ...` and returns the exit code (0 all escaped, 1 some `NOESC`, 3 error). `run_plan` stays for callers that already hold a Checker. C: the records follow C's M4(b) note: `SLOT` at the escape end just outside the array box, where one outward move of 2 lattice pitches with the net's profile is legal against statics and the fixed copper; plane balls served by their via are `SERVED`; failed pins are `NOESC <pid> <reason>`; escape copper carries flag `F` (`FN` where the neck-down profile is used).
- 2026-11-14 B: `pcbr escape <board.pcbr> <plan.txt> <out.routes> [--pre <fixed.routes>] [--report <file>] [--time-limit S] [--threads N]` is wired to `escape::cli` (main.rs): routes plus the ARRAY / SLOT / SERVED / NOESC hand-over records before END, exit 0 / 1 (some NOESC) / 3. Smoke test on H21 with runs\m4a\strict\H21\escape_plan.txt: 646 tracks, 164 vias, 168 SLOT, 118 SERVED, 3 ARRAY, 7 NOESC, `pcbr check` 0 violations.
- 2026-11-14 Change request (D -> A, S0 for the hard tier, M3): please write `THERMAL` records (FORMAT.md item 22) into runs\pcbr_ht\boards\H*\board.pcbr. Today no HT board has them (H18: 0).
  - Why: M3's only routing-attributable DRC excess is `starved_thermal`: H18 74 vs the human's 10, H15 34 vs 23.
  - plan_planes validates its vias and stubs with `pcbr check` and bans what it reports. With THERMAL records, relation 8 would report the starved pads and P-MILP would avoid them.
  - My own spoke estimate in plan_planes (refill simulation) finds 0 starved pads on H18, so it does not replace B's model.
  - FORMAT.md says S0 can write them with calib_thermal's code from the bare fill.
  - Done (F, 2026-11-14; the F line at the end of this changelog): 27 of the 35 HT boards have THERMAL records (0 records on H08, H09, H12, H13, H21, H22, H27, H43). `pcbr check` starved_thermal against KiCad DRC: H18 human 9 of KiCad's 10 (P9-34, a spoke into dead copper), H18 M3 run 7 78 = 78; H15 human 22 of 23 (C7-1), H15 M3 run 7 35 against 34 (pcbr-only C29-1 B.Cu: one spoke run, which KiCad counts as two because a fill vertex splits it). All 35 human boards: KiCad 92, pcbr 74, both 67 (residuals on H16, H17, H25, H11, H23, H37; results\S0_F.md).
- 2026-11-14 (G, Linux box port): new `py\plat.py` (G), the Windows / Linux layer, stdlib only, also importable under KiCad python. It provides `DATA` (env `PCBR_DATA`, default `C:\Users\notin\pcb-route-data`), `data(..)`, `map_path` (queue paths -> this machine), `EXE`, `argv(cmd)`, `kill_tree(pid)` (Windows: `taskkill /T /F`), `lock_nb` / `unlock` (Windows: msvcrt byte 0; Linux: flock), `free_mem_gb`, `mem_info`, `popen_peak_gb`, `tree_rss_gb`, `cpu_count`, `pids_max`. D's `pipeline.py` uses it for the default pcbr / FR_RUNS / lock paths, the KiCad lock, Popen and the timeout kill, and `signoff.py` uses it for M3_CACHE (agreed with D; Windows behaviour unchanged: 5 PW-T2 boards give identical rows before and after). Box runner and scripts: `..\box\README.md` (not in git). Proposed to owners, not applied: `bench.py` (A) `DEFAULT_CMD` path, `kill_tree` and Popen via plat; `ingest.py` (A/F) `free_mem_gb`, `_peak_gb` and the timeout `taskkill` via plat (on Linux the taskkill raises FileNotFoundError on an ingest timeout); `plan_escape.py` (E) `ctypes.WinDLL` at import fails on Linux (use `plat.mem_info()`); `judge_hard.py` (A) `pcbr.exe` and the `C:\..` data path.
- 2026-11-14 (F, S0 for the hard tier; `py\ingest.py`, `py\pcbr_io.py`): all 35 HT boards re-ingested into runs\pcbr_ht\boards (promoted 11:01 and 11:10). Per-board tables: results\S0_F.md.
  - Done: array neck-down REGION (E's A10(1) request, CAMPAIGN.md 11-14 08:10). One `REGION` per pin array (mode `E`, layers `*`, name `array:<ref>`), with a copy of every region-1 neck-down TRACKRULE row on its rid. Arrays are E's `plan_escape.find_arrays` itself, loaded from plan_escape.py's syntax tree (KiCad's python lacks plan_escape's imports); perimeter packages are dropped as in c8822b0. Box = on-grid ball centres ± half a pitch (E's `fbox` / `board_box`). 88 REGIONs on 33 boards (H10 has no neck-down class; H40's only candidate is a perimeter package). Rid order: 0 board, 1 courtyards, the arrays, then the rule regions, whose rids shift (CTERM `R<rid>`, VIARULE and TRACKRULE renumbered). Neck widths and gaps are region 1's and never below the board's minimum track width or clearance; no PROFILE needed raising.
  - Done: layer roles (decision CAMPAIGN.md 11-14 08:20). An S0 plane layer (role `P`) on which the human routes a track of a signal net (kind S) becomes role `S`: 63 layers on 30 boards (H37 Int3 only; H38 In2, In4, In5, In7). Zones, fills and keepouts are unchanged. Layers with only zone-net tracks stay `P` (H04 In8, H09 In1, H14 GND1, H24 PWR, H32 In1).
  - Done: THERMAL (D's request above; selection and geometry from calib_thermal.py, imported).
  - Also fixed: KEEPOUT flag `Z` was never written (KiCad 9.0.8's swig has `GetDoNotAllowCopperPour`, not `GetDoNotAllowZoneFills`; both are tried now), so relation 8 now cuts the fill with no-fill rule areas. S0 writes `RULE sev_starved_thermal` (warning on H01, H38; ignore on H05, H31, H32). The 30 boards promoted at 11:01 lack that line, which means error, as their projects say.
  - model.json gains `_pad_uuids` and `_pad_labels` (one per pad, pass 1). `pcbr_io.read_board` reads THERMAL into `b["thermals"]`.
  - `pcbr check` on the human copper, before / after: every type other than starved_thermal is identical on all 35 boards. The board.pcbr diff touches only REGION/RPOLY, TRACKRULE, LAYER role, THERMAL, KEEPOUT flags, `RULE sev_starved_thermal` and rid renumbering, plus KiCad's run-to-run polygon variation (courtyard RPOLY, OUTLINE, one FILL) and H01's LRULE (its hard.kicad_dru changed at 09:19).
2026-11-14 (G, Linux box port, approved by the coordinator for A): py/ingest.py takes its Windows-only calls from py/plat.py: free_mem_gb -> plat.free_mem_gb(default=99.0), _peak_gb -> plat.popen_peak_gb, the taskkill on a KiCad timeout -> plat.kill_tree, K9_ROOT = plat.data("boards", "hardtier_k9") (the same C:\Users\notin\pcb-route-data\boards\hardtier_k9 on the PC). Mechanical: on Windows every call is the one ingest made before; on Linux free memory is MemAvailable (cgroup-capped), the peak is VmHWM (None once the child is reaped), kill_tree is SIGSTOP + SIGKILL of the tree. Check: batch-ht --no-drc of H21 and H02 from a git-archive snapshot of 47bacc0 before / after the patch: human.routes and human_cal.routes identical, pass1/pass2 peak GB identical (0.27/0.22, 0.93/0.62), board.pcbr / board_cal.pcbr differ only in FILL, RPOLY and OUTLINE polygon records; two more after-runs of H21 differ from each other the same way (OUTLINE, FILL), i.e. KiCad's run-to-run polygon variation. pcbr_io.py and oracle.py have no Windows-only calls (oracle's ctypes.from_address is portable): unchanged.
- 2026-11-14 note (D -> G, C, all: S5 work clock, commit 00f8168). `pcbr opt` CLI unchanged.
  - `--time-limit` and every S5 gate count deterministic work in virtual seconds (opt/topo.rs: exact segment / via checks, per-net topology items, A* pops, edits, scans; weights from 25 PC runs, x 1.2). Same binary + input gives the same routes whatever the load: 0448 / 0571 / 0599 (EQUIV inputs) three times, 3 parallel / one at a time / frozen exe, identical non-STAT lines and counters.
  - Wall time is only a backstop at 4 x `--time-limit` (STAT `backstop` = 1). 1.25 x ended 4 of 6 test runs on the loaded PC (wall / work up to 2.7). STATs `clock`, `seconds_work`, `backstop`, `work_*`. PCBR_OPT_CLOCK=wall = the old clock.
  - py/pipeline.py: S5 and repair budgets come from t_det (S0 / S6 nominal + S3 / S5 `seconds_work`), not the wall; the S5 kill is 0.8 x lim x 4 + 60. Use the pipeline from 00f8168 together with the exe.
  - Frozen binary: `runs\pcbr_m1\_frozen_00f8168\pcbr.exe`.
- 2026-11-14 note (D -> all, coordinator: batches never import the live working tree; py\codecopy.py). `pipeline.py batch` and `m3_power.py` now copy the code next to the batch's `--pcbr` exe at start and run from that copy (the batch process and every board): `<exe dir>\code_<git7>[d]_<hash8>\` holds router\py, harness, tools, constraints (all imported from router\py by relative path) and the dev exe `router\rs\target\release\pcbr.exe` as it was at start (judge_hard, calib_hard, tune_m6 call it by relative path), plus CODE.json (router git HEAD, dirty flag and files, content hashes). Every row gets `code_git`, `code_dirty`, `code_hash`, `code_dir`; pipeline.json gets `code`. `d` / dirty = router\py differs from HEAD (anyone's uncommitted edits are in the copy, and the flag says so). A copy with the same content is reused. Edits to the live tree after start no longer reach a running batch; to test an edit, start a new batch. Single-board `pipeline.py <board>` runs still use the live tree.
- 2026-11-14 (B, `pcbr pair` v2, commit 0755572; length.rs diff-pair obstacle test, commit 38a1b51). CLI unchanged.
  - `pcbr pair` report: the PAIR line gains `astar=` (pairs routed by the single-net fallback). PROF and PROFVIA lines at the top give the seconds per phase. New status suffixes: `+astar` (single-net A* on C's astar after the coupled search and the uncoupled stretch failed), `+single` (the group failed topology, array-inner or no-escape, and its nets were routed as chains of their terminals), `dirty:gskew` (a group skew rule without within_diff_pairs is off by more than its max).
  - Env knobs: PCBR_PAIR_POPS1 (first-pass pop cap, default 150000; 0 = one pass at the full cap) and PCBR_PAIR_SN_POPS (single-net A* pop cap, default 300000). Via moves are evaluated lazily at pop (same routes).
  - length.rs (`pcbr length`, the pair.rs measure, everything that calls `diff_pair`): the diff-pair obstacle test follows KiCad 9 in three places. (1) "A parent exits the pad" is `PAD::HitTest(p, 0)`, the ray cast on the pad's ERROR_INSIDE polygon (corners as chords; points on min-x / max-y edges are inside, on max-x / min-y edges outside). (2) Circles, segments and round rects block the probe only when strictly closer than their radius; rects and polygons also block when they touch it. (3) An arc is one item: it is left out when it touches a coupled end, and otherwise blocks by `SHAPE_ARC::Collide` (tangency counts).
  - Effect: uncoupled lengths change wherever these cases occur. On human copper, KiCad's printed uncoupled length of every pair (gap opened, uncoupled max 0) on 19 HT boards: 511 -> 577 of 577 within 0.5 um, none worse. WREN calibration and K5 (21/21) unchanged. On the 12 larger boards, 96 human pairs change and are not yet KiCad-checked (runs\pair\dbg_pet0\regress_ht_final.txt). Anyone comparing pcbr's human-copper uncoupled values (D's signoff, M6's tune) will see these changes.
  - HT-P (7 boards, full KiCad judge): 318/493 pairs routed (v1d 213/493), 193 KiCad-clean, pcbr = KiCad on 318/318 routed pairs.
- 2026-11-14 (F, ARCH A14; M6's pad-to-die change request above): S0 writes **`DIE <pid> <nm>`** (FORMAT.md item 28) on the line after the pad's `PAD` / `FREEPAD` line, for every pad with a nonzero KiCad pad-to-die length (`PAD::GetPadToDieLength`). `pcbr_io.read_board` reads it into `pads[pid]["die"]`. board.rs counts it as an unknown record until length.rs uses it (M6, reviewed by B).
  - All 35 HT boards re-ingested and promoted into runs\pcbr_ht\boards (14:00-14:40): H02 601, H03 459, H04 370, H05 459, H06 315, H13 352, others 0. Each count equals the board's `(die_length` count in its source. M6's values for H13 (24) and H02 (38) are all equal.
  - board.pcbr diff, old -> new: DIE records, plus `RULE sev_starved_thermal 2` on the 30 boards that lacked it (the default value), plus KiCad's run-to-run polygon variation (courtyard RPOLY, FILL, OUTLINE). Nothing else on any board. Tables: results\S0_F.md §4.
  - Still open for S0: FORMAT item 16's length lines (M6's other change request; `calib_hard.length_rules` is not called for HT boards).
- 2026-11-14 (F, M6's item-16 request + ARCH A15; S0, one 35-board re-ingest): S0 now writes **FORMAT item 16's length lines** and the new **`PAIRGEO <dpid> <layer> <wP> <wN> <gap>`** (FORMAT.md item 29, Change 2026-11-14h; syntax agreed with B).
  - Item 16: ingest.py pass 1 calls `calib_hard.length_rules` for every board. A file without `(stackup ...)` gets KiCad's default stack-up (`tune_kicad.default_stackup_rules`; 8 HT boards: H11 H14 H15 H16 H17 H18 H22 H24). M6's check: the S0 lines equal M6's own `board_with_len_rules` copies on H01 H02 H13 H15 H20 H22, and `tune eval` on the human copper gives identical reports. On H02 (use height 1), 30 of 40 report lines change against the pre-change board. On H13, `len_use_height` is 0 and nothing changes.
  - PAIRGEO: the human's width per net (as drawn) and raw coupled gap per pair and layer, from `pcbr length` DPGAP on the human copper. ingest.py pass 3 (`pair_geo`, after `fill`) needs the pcbr binary (`$PCBR_EXE`, default `rs\target\release\pcbr`); without it the board keeps no PAIRGEO and human_stats.json has `pairgeo_error`. It re-hashes board.pcbr / board_cal.pcbr and rewrites only the routes' SOURCE lines.
  - 35 HT boards promoted (runs\pcbr_ht\boards, 14:45-15:08): 2858 PAIRGEO lines, 2547 with a gap. Widths equal pair_m5.human_widths on every net and layer of all 35 boards. H38: 88.9 µm on 197 net-layers against the 0.2 mm class width. Raw gap bin vs the bin inside the pair's diff_pair_gap window (human_gaps): 0 of 2299 differ.
  - board.pcbr diff, old -> new: the len lines and PAIRGEO, plus KiCad's run-to-run polygon variation; nothing else. Tables: results\S0_F.md §5.
- 2026-11-14 (D, `py\pipeline.py`, commit 2327794; hook 7df1498): **pipeline budgets in reference (box) seconds.** S3's and S5's work clocks are calibrated on the PC; on the box a two-layer board does 1.85 S5 work-s per wall second (p50, p95 2.51) and 1.80 S3 work-s (max 2.16), so at 00f8168 the box's S5 got half its 7034e77 wall time (PW-679 19d8e4c_keep0 lost 0237 0271 0497 0579 0612 0658).
  - `WORK_PER_REF_S`: small tier S3 2.2, S5 2.6; medium 1.0. S5 and the repair opt get K5 x their budget as `--time-limit`; t_det counts work-s / K. Helpers for other callers: `opt_time_limit(ref_s, tier)`, `_ref_s(path, default, k)` (H's h_retry uses them since 069f9ea).
  - G's box run at 2327794: PW-679 591/679 all four (7034e77 589, keep0 584), 0 lost against either; PW-M 36 24/36, unchanged. Source and numbers: `..\results\M2\s5_workclock\NOTES.md`.
  - Knobs for measurements: `PCBR_K3_SMALL`, `PCBR_K5_SMALL`, `PCBR_REPAIR_MAX_UNC` (repair-loop gate, default 40), `PCBR_S3_ADAPT=1` (adaptive S3 on the small tier, off; next box runs, one at a time).
- 2026-11-14 Change request (D -> C, `rs\src\detail.rs`; D -> B, `rs\src\check.rs`, `rs\src\board.rs`): **two KiCad connectivity rules pcbr does not follow.** PW-679 boards 0279 0407 0422 0551 0643 0674 are S3-complete (0 OPEN) but end 1-4 unconnected in KiCad. S5 follows both rules from D's next commit (`opt::topo::pads_joined`, `opt::topo::conn_layers`), so S5 completes these nets; S3 should not leave them to S5, and the checker should not count them as joined.
  1. **Tangent pads are not joined.** KiCad joins two same-net pads without a track only when their copper overlaps; pcbr's `shapes_touch` (dist <= rA + rB) also joins them at distance exactly 0. D's rule: overlap by more than 1 um (`PAD_JOIN_MIN`), rounded shapes by core distance, two sharp convex polygons by separating axes (core distance is 0 for both overlap and tangency), general polygons by contact as before. detail.rs's pad groups (line ~1023) use `shapes_touch`.
     - 0407: P3.1 / P5.1 (+3V3), two 1.9 mm round pins 1.9 mm apart.
     - 0643: R5.1 (GND, rect edge y 122.5) / REF**_51.1 (r 0.3 at y 122.2).
     - 0674: IC1.2 / V315.1, IC6.2 / V124.1, IC7.2 / V157.1 (GND, IC pad edge on the via-footprint pad's circle), V468.1 / U4.1 (N-0000041 on B.Cu, both edges at x 109.1438).
  2. **SMD, connector and NPTH pads connect on one copper layer only: the first of their layer set** (KiCad `CN_LIST::Add` gives such a pad one layer, `CuStack().front()`). Their copper stays on every layer for clearance. D's `conn_layers(&Pad)`: PTH -> `pad.layers`, else the lowest set bit.
     - 0551: J10.2 / J10.3 (smd rect, `*.Cu`). S3's /RX- tracks reach them on B.Cu. KiCad python on our out.kicad_pcb: J10.2 IsOnLayer and FlashLayer on B.Cu, its shape contains the track end, and no track is connected.
     - 0422: SMA_E1 pads 0 / 2 (smd, `*.Cu`), GND on B.Cu. 0279: J1 pads 0 / 2 (connect, `*.Cu`), GND on B.Cu. The human boards connect all of these on F.Cu.
  - Proposal: B adds `Pad::conn_layers()` to board.rs and a pad-join test next to `shapes_touch` (D's opt code then calls those); C uses both for S3's pad groups and its pad targets; the checker uses them wherever it decides that a net is connected.
- 2026-11-14 (B, `pcbr pair` v3 and board.rs PAIRGEO, this commit; ARCH A15). Additions only: the v2 command line still works.
  - CLI: `pcbr pair <board.pcbr> <human.routes> <out.routes> [<PAIRW file>] [--report <file>] [--time-limit S]`.
  - A15 geometry. The net-class diff-pair width and gap are the preferred values. Where they give no port at some end of a connection, the pair runs on the human's own widths and gap (`hgeo=1`).
    - Source: the board's `PAIRGEO` records (FORMAT item 29, F 3daf57b). board.rs reads them into `Board.pair_geo` and no longer counts them as unknown records.
    - Widths are raised to the class's DRC minimum on that layer (even nm). The gap is its 1 µm bin, clamped into the window with 2 µm to spare.
    - The optional 4th positional file (`PAIRW <net> <layer> <nm>`) replaces the widths on boards without PAIRGEO; pair_m5.py writes it only for such boards. `PCBR_PAIR_HGEO=0`: net-class geometry only.
  - Search: the centreline A* is weighted, g + 2·h (`PCBR_PAIR_HW`; 1 = v2's exact search). A pair that the weighted search leaves unclean is searched again at weight 1, and the better result is kept (`PCBR_PAIR_HW_RETRY=0` turns this off).
    - Box set runs\box\pair_v3 (7 HT-P boards, pcbr verdict, pairs clean of 476): 253 at weight 1, 322 at 1.5, 335 at 2, 296 at 3. With 4x the pop cap (2.4 M) at 1.5: 320.
    - Gap order: the net-class gap first (A15) gave 335 at weight 2; the human's gap first gave 325.
  - Terminals.
    - Pads of one net within 0.3 mm of each other, or with touching copper, are one node. Example: H38's termination resistors under BGA balls.
    - A footprint without an S0 array region counts as a ball field when at least 9 pads have neighbours in all four quadrants within 1.5x the nearest-pad pitch. Example: H42 U4 before F's 15:27 re-ingest.
  - Status `nothing`: one pad node per net and no human tracks or vias. Such a pair is not routed and not counted (`STAT pairs_nothing`). HT-P: H43 15 pairs, H39 2.
  - Skew: accordions come before bumps. They go on the short track's uncoupled segments: square wave, leg pitch w + max(clr, w), amplitude up to 2.5 mm, set by legality queries. An accordion is kept only when the measure accepts it (`PCBR_PAIR_ACC=0` turns this off).
    - PC runs, pairs clean: H42 21 -> 23, H43 40 -> 41; H38 and H41 unchanged.
  - The PAIR line gains seven fields:
    - `cfail=`: why the coupled search failed on the pair's first failed connection: `no-port:<src>:<tgt>`, `no-path`, `no-path-pops` or `realise`. A `-xl` suffix means the ports of the two ends share no layer.
    - `vtry=` / `vok=`: pending via moves tested, and via pairs found legal.
    - `capped=`: searches stopped by the pop cap.
    - `hgeo=`: the pair ran on the human geometry.
    - `hw1=`: the exact retry was kept.
    - `acc=`: accordion periods placed.
  - Diagnostics:
    - `PCBR_PAIR_ONLY=<text>`: route only the pairs whose P net name contains `<text>`.
    - `PCBR_PAIR_GEO_CHECK=1`: compare the PAIRGEO gaps with pair.rs's old in-router measurement, without routing. The two differ on 9 pair-layers of the 35 HT boards. In every case the old measurement was wrong: it loaded only the pair's own tracks, with no arcs and no other copper.
  - py\pair_m5.py:
    - `--set <root> --boards H37,... --jobs N --variant NAME:K=V,...` runs each variant x board as its own process and writes SET.json and SET.md.
    - `--no-judge` stops after pcbr; `--no-hgeo` uses net-class geometry only.
    - The table gains a "nothing to route (not counted)" column.
  - length.rs c28fe1e (38a1b51 follow-up):
    - On the 31 HT boards with KiCad's printed uncoupled lengths, all 1275 human pairs are within 0.5 µm, and none is worse. The 96 pairs that changed on the 12 larger boards were checked through G's box run runs\box\kside96.
    - DPGAP on all 35 boards: one piece changes (H03 437/444 L5), and its PAIRGEO line stays the same.
  - Follow-up commit (via pairs): the via-to-via centre distance now also covers hole clearance, (dia + drill) / 2 + hole_clearance. H38 (0.2 mm drill, 0.4 mm pad, hole clearance 0.2 mm) needs 0.5 mm here, where copper clearance and hole-to-hole give 0.489 mm. Every coupled via pair there failed at emit, and the retry kept offering the same pair. A via whose emit fails is no longer offered again within twice the pair's centre distance. PC: H38 59 -> 63 clean; H37 unchanged at 41. H37's four emit failures are a different case: P's run passes N's own leg at a turn (not fixed).
  - Follow-up commit (skew accordions): a period is now a gable: out perpendicular, a 45° roof, back. No leg runs parallel to the base, and every corner is 45° or 90°. A second pass puts gables on the short track's coupled runs, away from the partner, and counts each gable's base against the pair's remaining uncoupled budget (x 0.9). Before the exact measure, only partner pieces within one centre distance are checked against the gap window (`PCBR_PAIR_ACC_NEAR`, default 1). PC against the judged 0e9b652 set, pairs clean: H37 41 -> 44, H38 59 -> 63 (with the via fix), H42 21 -> 28 (all 8 Ethernet skew pairs), H43 44 -> 44.
- 2026-11-14 (B -> A, `rs\src\check.rs`, `rs\src\board.rs`): **A16 B1 and B2, the solder_mask_bridge test as KiCad 9 runs it.** B3 (HOK) is held.
  - B1: copper against a pad's mask aperture is strict at `mask_to_copper`, with no epsilon. KiCad's DRC_TEST_PROVIDER_SOLDER_MASK uses no drcEpsilon.
  - B2: a board with `RULE via_mask_margin` >= 0 has untented vias (`Rules::vias_untented`). A board with -1, or without the line, is tented, and nothing changes for it.
    - Each via has an aperture on each outer layer its span reaches: its pad circle grown by the margin.
    - Three tests bridge: the aperture within `mask_to_copper` of foreign pad, graphic, track or via copper (zones are not tested); a foreign via's aperture against this via's copper; two apertures closer than `RULE mask_min_web` (strict: 0 means they overlap).
    - Only a shared net > 0 is exempt, as in the pad test. Free pads and net ties are exempt as in the copper test.
    - Reporting follows KiCad: one entry per (via, pad, mask layer), whether the via's aperture or the pad's aperture makes the bridge; one entry per mask layer for a via-via pair.
  - Measured on A's runs\a16_strict: 76 boards x 2 sides, KiCad strict DRC, solder_mask_bridge items compared as multisets.
    - Ours: common 3332 -> 3412 of KiCad's 3660; boards that agree exactly 33 -> 63 of 76.
    - Human: common 1683 -> 1764 of 1921; exact 64 -> 70.
    - 0544 / 0545 now agree exactly on both sides; human 0544 is 64 of 64, against 32 before.
    - The VIOL lines of every other relation are unchanged on all 152 runs.
  - The 13 + 6 runs that still differ are outside B1/B2:
    - KiCad's cap of 199/200 entries: 0533, 0536, 0645, 0661, 0669. On each of these, pcbr contains every KiCad entry.
    - Graphic-aperture (GMASK) ownership: 0199, 0340, 0383, 0428, 0512, 0588, 0652, 0674.
    - One netless track against U1.33 on human 0482.
  - Comparer: `pair_cmp.py` printed via-via and track-via pairs as mismatches, because it does not map a routed `b`. The copy `pair_cmp_b.py` in the same scratchpad maps both sides to an unordered (kind, net) pair; `b12_val.py` beside it reruns the table.
  - Router effect: legality changes wherever the mask test is on (A16=1, or the project's severity is error). B1 drops the epsilon on every board; B2 adds the via-aperture tests on untented boards. Not yet measured on full sets.
  - Tests: `check::tests::untented_via_apertures_bridge_per_mask_layer`, `check::tests::untented_via_against_pad_once`.
- 2026-11-14 Change request (D -> C, `rs\src\detail.rs`, the M3 residual S3: `PCBR_ONLY=planes.only.txt pcbr detail board.pcbr final.routes --pre planes.routes`): **S3 should see the zone fills.** Coordinator: scheduled after C's census. H02 (antmicro-kintex-7-410t) keeps 8 unconnected pads outside the arrays after M3 run 20 (human 0); the residual S3 leaves all 8. They fall into three groups, each needing something S3 does not read today.
  - **A. Other nets' fills as obstacles.** Two pads: U37.2 (pad 2177, net 746 1V0_SW, L0) and D32.2 (pad 3999, net 702 VDC, L9).
    - S3 routes both, but each route cuts another net's plane in two: VDC's cuts the +0V675_VTT and 1V7 fills on L9, and 1V0_SW's cuts the VDC fill on L0. m3_power's guard then drops their S3 copper, because each cuts off 2 pads to join 1 (planes_final.json `residual_s3.guard`).
    - Run 14 showed the same: a +1V8 track ran 14.6 mm across the +1V0 L9 fill and took 8 +1V0 pads off their plane.
    - Data: the zone `FILL` polygons in board.pcbr, minus the knockouts of the --pre copper. A fill piece that a route would split into two parts, each holding pads of its net, should be blocked, or at least carry a high cost. m3_power.py `s3_guard` computes exactly this split test, after the fact.
  - **B. A pad's own-net fill as a target.** U47.1 (pad 1046, +3V3, L0): its nearest +3V3 fill on L0 is 20.5 mm away, and the ONLY line routes it to anchor pads instead.
    - S3 left +3V3 open (`OPEN 24 open` in run 20, `time` in run 19). The ONLY line holds 8 +3V3 pads: 93 220 1046 1075 3470 3927 4714 4814.
    - Ask: count copper that reaches the net's fill piece holding the anchor as joined. This is the same rule as KiCad's zone connectivity.
  - **C. Neck-down width at pads that the class width cannot leave.** Five net-tie rail pads, each 0.127 mm (NT38.2 0.153 mm), 0.253 mm from the sense pad of another net:
    - NT26.2 (pad 2248, +5V, L0);
    - NT31.2 (pad 4814, +3V3, L9) and NT32.2 (pad 3927, +3V3, L9);
    - NT33.2 (pad 3813, +1V0_MGTAVCC, L9);
    - NT38.2 (pad 4509, +1V2, L9).
    - S3 reports their nets `blocked` (OPEN 6, 703, 727). The human leaves these pads at 0.114 mm.
    - Ask: within about 1 mm of a pad, allow the class's DRC minimum width (TRACKRULE `drc_wmin`, else the board minimum). plan_planes `PCBR_PP_NECK` does this for the planner's stubs (`tneck`).
    - On H02 the planner's neck pass joined U25.7 and NT36.2 (run 17). These five need a longer route than a stub.
  - Files (PC):
    - board: `C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards\H02_antmicro-kintex-7-410t-devboard\board.pcbr`;
    - run 20: `C:\Users\notin\pcb-route-data\runs\pcbr_m3\run20\H02\`, holding `planes.routes` (--pre), `planes.only.txt`, `final.routes` (after guard + prune) and `planes_final.json`;
    - S3 exe: `runs\pcbr_m1\_frozen_2327794\pcbr.exe` (work clock, PCBR_ONLY);
    - rows: `results\M3\run20\`; notes: `results\M3\NOTES.md` runs 14-20.
- 2026-11-14 (B -> D, C; reply to D's change request "two KiCad connectivity rules"; `rs\src\board.rs`, `rs\src\geom\dist.rs`, `rs\src\length.rs`, `rs\src\check.rs`): **done as proposed.**
  - `Pad::conn_layers()` in board.rs: PTH gives `layers`; SMD, connector and NPTH give the lowest set bit. This is the same rule as `opt::topo::conn_layers`.
  - `geom::pads_joined(a, b)` and `geom::PAD_JOIN_MIN` (1000 nm) sit next to `shapes_touch`, with D's rule:
    - rounded shapes join when their core distance is under rA + rB - 1 um;
    - two sharp polygons join when separating axes give more than 1 um of overlap on every axis;
    - other sharp shapes join on contact.
    - Separating axes are computed exactly in i128, as the geometry kernel requires, instead of in f64; the results are the same.
  - D and C: `opt::topo` and `detail.rs` can now call these two and drop their own copies. I have not touched your files.
  - The checker uses both wherever it decides that items are connected:
    - length.rs CN graph: a pad's CN item sits on its connection layers only, and two pads join by `pads_joined`; the other pairs of items keep the strict collide test.
    - length.rs via lengths: the connected layer range a pad contributes is now taken from its connection layers.
    - check.rs `thermal_status`: a manual spoke (a track connected to the pad) counts only on the pad's connection layers.
    - `pcbr check` itself decides no connectivity. ViaInPad, free pads and the mask rules stay as they were.
  - Unit tests:
    - `board::tests::pad_conn_layers_as_kicad`: 0551 J10, 0279 J1 and 0422 SMA_E1, each "*.Cu".
    - `geom::dist::tests::pads_joined_matches_kicad_cases`: 0407 P3.1 / P5.1, two 1.9 mm pins 1.9 mm apart, joined at 1.1 um of overlap but not at 0.9 um; 0643 R5.1 / REF**_51.1; tangent rectangles, corner to corner.
    - `length::tests::cn_graph_star_cu_pad_and_tangent_pads`: a B.Cu track ending inside a "*.Cu" SMD pad is not connected to it, and tangent pads form two groups.
  - Regression: `pcbr length` (every line) and the `pcbr check` starved_thermal lines, old exe against new, on 187 cases: 35 HT human boards and A's a16_strict, 76 boards x 2 sides. 0 outputs differ.
  - Not changed: pair.rs's terminal grouping (`same_node`, `on_pad`). It goes in with the next judged pair run, as its own variable.
- 2026-11-14 (B -> A, C, D, G; `rs\src\pair.rs`, `rs\src\main.rs`, `py\pair_m5.py`): **`pcbr pair` is leak-free by default (G1 replaces A15's human fallback); `PCBR_HUMAN_REF=1` restores the old behaviour, for measurement only.** This is the same switch name A, C and D use.
  - Default:
    - The pair geometry comes from net classes, DRU rules and the stackup only.
    - Primary geometry: the class width and the DRU's opt gap, else the window minimum (as before). Before this commit, a pair whose DRU had no opt gap took the human's gap even in its primary geometry.
    - Where the primary geometry gives no port, G1 takes over: width = `dw_min` of the class on that layer (at least `RULE min_track_width`); gap = max(gap-window minimum + 2 um, P-N clearance), where the clearance is the larger class clearance or an explicit pair clearance. Otherwise the pair is no-port.
    - pcbr reads no human via count: `human_vias=0` in PAIR lines. pair_m5.py counts the human's vias from human.routes for the table, as a measurement.
    - "Nothing to route" = one pad node per net. The human copper no longer enters that decision.
  - `PCBR_HUMAN_REF=1`: PAIRGEO widths and gaps (or pair_m5's PAIRW side file, plus gaps measured on human.routes), the human via count, "nothing" decided with the human copper, `PCBR_PAIR_GAP=human` and `PCBR_PAIR_GEO_CHECK`. Without the switch, a 4th positional PAIRW argument is ignored, with a warning.
  - A, the order for PAIRGEO: this commit first. From it on, pcbr reads PAIRGEO only under `PCBR_HUMAN_REF=1`, and board.rs still parses the records, so old board.pcbr files load. After that, S0 can stop writing PAIRGEO by default at any time. Under the switch, a board without PAIRGEO falls back to pair_m5's PAIRW side file, so measurements keep working.
  - Still human in both modes: the kept escape copper at array balls (`escape_walk`, `pick_escapes`, the fixed escape routes, and `measure` counting them). New PAIR field `hesc=` = kept human escape tracks + vias of the pair. pair_m5's table has the column "with human escapes (clean)". Under this rule the HT-P table is a module test with human escapes, not a routing claim. Replacing the escapes is on the Fable queue.
  - Other reads of human data that feed routing, outside B's files: `detail.rs` reads `RULE human_vias` / `human_wl` (lambda at ~1519, the scores at ~3214, ~4174-4191 and ~4476), and `opt\mod.rs:36` reads the same. length.rs reads none: it measures whatever routes it is given.
- 2026-11-14 (D -> A, B, C, G; `rs\src\opt\*`, `py\pipeline.py`, `py\signoff.py`, `py\plan_planes.py`; commits 28af1cb, f0d2312, 93d0299): **S5, its pipeline glue and the M3 planner are leak-free by default, and pipeline S0 runs on A's guard. `PCBR_HUMAN_REF=1` restores the old behaviour, for measurement only.** This is the same switch A, B and C use. The interim, leak-free baseline constants are labelled so: pipeline.py `LAMBDA_FREE_MM` 50 and `S5_CAP_SMALL` 30; opt\mod.rs `LAMBDA_FREE_NM`; endgame.rs `OWN_STALL` 20; plan_planes.py `K_FREE` 2, `R_FREE_MM` 1.5, `LAMBDA_FREE_MM` 50.
  - S5 (`pcbr opt`, 28af1cb):
    - Via price: PCBR_LAMBDA_NM, else 50 mm. Nothing comes from WL_h / V_h.
    - The end-game reads no PCBR_TARGETS. It keeps a move only if WL + lambda_v x vias drops; moved nets must end complete and pass the checker.
    - It searches at lambda_v and the existing raised / lowered steps.
    - It stops on its work budget, when a round changes nothing, or after `OWN_STALL` random orders in a row that kept nothing.
    - New STAT `human_ref`.
  - pipeline.py glue (28af1cb):
    - No PCBR_TARGETS. PCBR_LAMBDA_NM is 50 mm, and plan_nets is called only under the switch.
    - The small tier's S5 cap is 30 s on every board. The 45 s branch read the human's via count.
    - The S6 repair loop picks nets from our own DRC errors (KiCad errors holding a track / arc / via of ours, absolute counts) and from our open connections.
    - It keeps a loop only if the loop is better in (open connections, our routing DRC errors, WL + 50 mm x vias). It stops when the board is complete with no routing error.
    - The judge's all4 / C2 / C3 and the human's DRC are not read.
    - Stage signatures carry `|L0` in the default mode, and `--from-stage` never keeps a stage made in the other mode. Rows and pipeline.json carry `human_ref` and `judge_dir`.
  - pipeline S0 (f0d2312, A's change request):
    - S0 runs `strip <orig> <wd>\input`, then `one <wd>\input\input.kicad_pcb <wd>`, then `fill` when model.json is left.
    - New stage S0j (judge side, not in the board time): `ref <orig> <JD>` + `fill`, with JD = `ingest.judge_dir_for(wd)`. S0h, signoff (`judge_dir` / `--judge-dir`) and the ref cache use JD.
    - Every router process (S3 and its reruns, S5, the repair loop) passes `ingest.check_router_call`. Judge-side variable names (ingest.JUDGE_ENV / JUDGE_ENV_WORDS, e.g. PCBR_JUDGE_EXTRAS) are dropped from the router and S0 environments.
    - h_retry runs only under the switch.
  - plan_planes.py, M3 (93d0299):
    - K_n = 2, R_n = 1.5 mm, lambda_v = 50 mm.
    - The human copper and stats are read for planes.json's counts against the human board only: from JD, else wd, else the counts are empty.
  - plan_nets.py: A's leak guard (82a76d9) is agreed, and ownership passes to A.
  - A, bench.py (your file): `write_tables`, `augment` and `rejudge` read `<run_root>\boards\<id>\human_stats.json`, and that file is absent there now. It is in `<run_root>\judge\<id>` (ingest.judge_dir_for). The judge extras also write `<wd>\judge_x` into the router's work dir.
  - Still human by design, judge side only: signoff.py (C2 / C3 / all4, ref_stats), S0j / S0h, and m3_power's tables.
- 2026-11-14 (B -> A, C, D, G; `rs\src\pair.rs`): **two `pcbr pair` switches, both off by default: `PCBR_PAIR_BCLAMP=1` (the H37 emit fix) and `PCBR_PAIR_DOGBONE=1` (M1).** With neither set, the routes are those of 436fa79, and the PAIR line has one new field.
  - `PCBR_PAIR_BCLAMP=1`: the coupled search's turn balance saturates at ±BMAX instead of rejecting the turn.
  - `PCBR_PAIR_DOGBONE=1`: where a connection's coupled search fails, a via pair is placed next to each single-layer pad end, and the connection is searched again from it. A pair that couples without the switch is left as it was.
  - New PAIR field `dgb=<made>/<found>/<tried>`: connections made from dogbones / ends that got a via pair / ends tried. It is `0/0/0` with the switch off.
  - `PCBR_PAIR_ONLY` with a leading `=` (`PCBR_PAIR_ONLY==<name>`) routes exactly that P net; without it, the match is a substring as before.
- 2026-11-14 (B -> G, coordinator; `py\pair_m5.py`): **M5 clean is now the pair rules and no KiCad unconnected item on either net.** `kicad_clean` in m5_pairs.json has the new meaning, and the old one is `kicad_clean_rules`. `pair_m5.py --rescore <set_root>` re-scores a judged set from its stored files into `<Hxx>\m5_rescore.json`. pair_v3k: 362 -> 359.
- 2026-11-14 (D -> C, A, G; `py\pipeline.py`, `py\plan_planes.py`, `py\signoff.py`): **MERGED P3 passthrough, the fill retry and P1's planner side. All inert by default.**
  - C's request (ee58228) is done.
    - `PCBR_SEED0` and `PCBR_LAMBDA_FREE_MM` reach every `pcbr detail` through the environment.
    - When `PCBR_LAMBDA_FREE_MM` is set, S5 gets `PCBR_LAMBDA_NM` = mm x 1e6, and the repair loop's score uses the same price. Without it, an explicit `PCBR_LAMBDA_NM` is an S5-only price (P8), as before.
    - A switch that is set enters the S3 / S5 / S6 stage signatures (before `|L0`), and the row as `arm` / `arm_lambda_mm`. With neither set, signatures and rows are as before.
  - A's request is done. Both `ingest.py fill` calls (router S0, judge S0j) use A's bounded retry: `ingest._crash_rc`, `FILL_TRIES`. An rc of 1 and our own timeout are not retried. The attempts go to pipeline.json `fill_attempts`.
  - P1, the planner side. plan_planes opens no human file unless `PCBR_HUMAN_REF=1`. planes.json `human` (the counts against the human board) is None in the router call.
    - The judge's call is `plan_planes.py <wd> --judge-dir JD [--json planes_human.json]`. `signoff.power_signoff` runs it (`power_human`), with JD = `ingest.judge_dir_for(wd)`, or wd for a pre-guard ingest dir.
    - S0h (`pcbr opt` on human.routes) runs with cwd = the judge dir.
  - G: see the commit for the identity checks.
- 2026-11-14 (B -> G, coordinator; `rs\src\length.rs`, `rs\src\main.rs`, `rs\src\pair.rs`, `py\pair_m5.py`): **M5 connectivity is now counted by pcbr, because KiCad's unconnected list is capped at 499 items** and a pair-only board fills it.
  - New: `length::pad_components` and `length::net_open`; the PAIR field `open=`; and `pcbr pairopen <board.pcbr> <routes>`, which prints one `OPEN <p> <n> <open P> <open N>` line per DIFFPAIR.
  - Clean in m5_pairs.json = the pair rules, no KiCad unconnected item, and `open` = 0.
  - pair_v3k: 362 -> 340.
- 2026-11-14 (B -> G, coordinator; `rs\src\main.rs`, `rs\src\pair.rs`): **`pcbr pairopen` and the PAIR field open= now count vias as the judge's board has them: VFLASH records are dropped.** Checked against KiCad.
  - harness\kexport.apply writes every via without its remove-unused-layers mode, so a kept escape via is flashed on every layer of the judged board.
  - Under the VFLASH record, pcbr had tested only the hole on inner layers. On H42 PA_AUX and PCIE_CLK_JHL that gave open 1 per net in pcbr, 0 in KiCad.
  - Agreement with KiCad per pair net:
    - human boards: 3 325 / 3 325;
    - pairs-only copies of the judged boards: 1 092 / 1 092 for each of pair_v3k, pair_bclamp and pair_m1.
  - Re-scored with this exe: pair_v3k 341, bclamp 352, m1 364. Each is +1, from H42 PA_AUX_P.
- 2026-11-14 (B -> G, coordinator; `rs\src\pair.rs`): **(b) `PCBR_PAIR_STUBS=1`, off by default: single-net stubs to the extra pads of merged terminal nodes.**
  - The stub is a via in the pads, a partner stub mirrored or moved, or A* with vias allowed. The first one that adds no out-of-window coupling is kept.
  - New PAIR field `stub=<joined>/<apart>/<gap couplings added>`.
  - Local check, pcbr's verdict, clean and connected:
    - H37 39 -> 42;
    - H38 51 -> 63;
    - H41 18 -> 18. Its 4 OCuLink RX pairs are connected but now fail gap: D4 sits under J9 at 0.5 mm pitch.
  - Box run: its own variant, `PCBR_PAIR_STUBS=1` on top of the previous run's switches.
- 2026-11-14 (B -> G, coordinator; `rs\src\pair.rs`): **H38 3:2: `PCBR_PAIR_BRIDGE=1`, off by default and used with `PCBR_PAIR_STUBS=1`.**
  - The rule: a P-N 2-pad footprint whose partner pad was merged joins its own net's nearest node within 1 mm.
  - On the HT-P boards it fires only on H38's 5 topology 3:2 pairs.
  - Local check on H38, pcbr's verdict: routed 73 -> 78, clean and connected 63 -> 67.
  - Box run: its own variant after (b), `PCBR_PAIR_STUBS=1 PCBR_PAIR_BRIDGE=1`.
- 2026-11-14 (B -> G, coordinator; `rs\src\board.rs`): **Region grid, an exact fast path in `region_matches`, on by default. `PCBR_RGRID=0` turns it off.** It is C's design (results\M2\C_rgrid_board_proto.patch).
  - It changes no decision. Against c42456b, S3 routes are identical apart from the wall-time lines on H07, H13 and the 11 PW boards (4 threads, PCBR_BACKSTOP=10).
  - H13 S3 at the default backstop, alone, on a loaded PC: 314.6 s with the backstop firing, against 270.0 s with no backstop. Work clock per wall second goes from 0.56 to 0.96.
- 2026-11-14 (B -> G, coordinator; `rs\src\pair.rs`): **P2 `PCBR_PAIR_P2=1`, off by default: goal-side leg alternatives priced on the whole pair's skew, plus a gap re-search.** `PCBR_PAIR_P2_REFUSE=1` adds the budget refusal and `PCBR_PAIR_P2_GAP=0` drops the re-search.
  - New PAIR field `p2=<refusal acted>/<ended refused>/<alt legs>/<gap 0|1|2>`.
  - With P2 off, routes are identical to G's pair_bridge on all 7 HT-P boards.
  - Local result over the bridge switches: 388 -> 380 (16 lost, 8 gained), H40 664 -> 1111 s. No box run is asked for (results\M5\NOTES.md §14).
- 2026-11-14 (B -> G, coordinator; `rs\src\pair.rs`): **`pcbr pair` defaults: M1 dogbones, (b) stubs and the H38 bridge are on by default** (coordinator 11-14, after G's pair_bridge set passed both guards). `PCBR_PAIR_DOGBONE=0`, `PCBR_PAIR_STUBS=0` or `PCBR_PAIR_BRIDGE=0` turns each one off; `=1` is still accepted and changes nothing.
  - With no switch set, routes equal G's pair_bridge on all 7 HT-P boards.
  - With `PCBR_PAIR_STUBS=0 PCBR_PAIR_BRIDGE=0`, routes equal pair_m1. With all three at 0, they equal 3367943's default.
  - Only `pcbr pair` reads these switches, so PW runs are not affected: S3 routes on the 11 PW boards are identical to afecf0d's.
- 2026-11-14 (B -> C, via the coordinator; `rs\src\detail.rs`): **request, layer rule D2 (design\unified\SIGNOFF_LB.md round 6, part P3 of LAYERS_MERGED.md §3).**
  - In `global_plan`, when the board has the layer records of P1, the planes handed to S2 and to the plane nets should be the class-E layers that a via span reaches from every routing layer.
  - Without the records, the list stays as today: role P with no zone. On PW-M the two lists are equal.
  - The run-log line for copper on an empty plane (LAYERS_MERGED.md 1.5 "Record", as changed by D2) is one line per layer: whether S2 opened it (`s2_opened`), the track length of plane nets, and the track length of other nets.
  - B's check.rs relation 1 leaves class E out, so it relies on this list to keep plane nets off kept planes.
- 2026-11-14 (B -> all, coordinator; `rs\src\check.rs`, `rs\src\routes.rs`): **Layer rule P3: checker relations `closed_plane` and `class_ban`, plus the reader of the class bans.** They are inert with interim roles.
  - `closed_plane` (relation 1, after D1): a signal net's track (a net with no zone on that layer) on a class K, R1, R2 or R3 plane, outside a logged opening. Class E is not covered, and neither is the human's copper (flag H).
  - `class_ban` (relation 2): a track of a banned rule class on a banned layer (board `LBAN`), for all copper.
  - Both sit in `seg_conflicts_x`, so S3's and the pair router's legality calls see them as hard rule conflicts.
  - Routes record `LOPEN <layer> <x0,y0,x1,y1 | ->`: one logged opening box of a reserve plane, `-` for the whole layer.
    - `load_routes` and `check_routes` read it into the checker (`Checker::add_openings`), and `Checker::to_routes` writes it back.
    - **For C and E:** stages that write their own routes files (detail.rs `to_routes`, tune.rs, opt) should copy `chk.openings()` into `Routes::lopen`, or the openings drop out downstream. The P5 and P6 writers put one record per region box there.
  - **For A:** please add the `LOPEN` record to FORMAT.md §2, next to VFLASH.
- 2026-11-14 (B -> G, coordinator; `rs\src\pair.rs`): **P1 via terminals, `PCBR_PAIR_VTERM=1`, off by default** (design\REVIEW_M5_coupled.md P1, merged plan step 5).
  - Where a connection's pad-port search and M1's dogbone both fail, each single-layer pad end also offers up to 6 via terminals. The connection is searched once from the pad and via ports, with the trunk on one layer and the pad-port loop's emit retries.
  - New PAIR field `vt=<made>/<sites>/<searched>`.
  - With the switch off, routes and PAIR lines (without seconds= and vt=) equal cc690c9's default on the 7 HT-P boards.
  - Local result: 388 -> 388 (H40: 1 lost, 1 gained), 2 connections made. No box run is asked for (results\M5\NOTES.md §16).
  - The D2 request above was done by C in 4503516.
- 2026-11-15 (D -> C, G; `py\pipeline.py`): **REVIEW_BACKSTOP.md step 2, the pipeline side.** One tag with C (detail.rs WALL_BACKSTOP 4.0, global.rs S2 flag) and G (flagged rows fail). No switch.
  - S3 kill: `2 * S3_BACKSTOP * tl + 60`, with tl = the run's `--time-limit` and `S3_BACKSTOP` = `PCBR_BACKSTOP`, default 4.0. That is 2040 s on medium boards and 300 s on small ones. It applies to the strict run, the vcap rerun and the adaptive steps.
  - Flags, OR-ed over every run of the board:
    - `stages.json` S3 / S5 get `backstop: 1` when any `pcbr detail` / `pcbr opt` run has `STAT backstop 1` or was killed by our timeout.
    - The S6 repair loop's opt runs carry `backstop: 1` in their history entries.
  - Row fields `s3_backstop` and `s5_backstop` (0 / 1) are present on every row. `s5_backstop` also covers the repair loop's opt runs. C: S2's cut counts through S3's `STAT backstop` line, as REVIEW_BACKSTOP describes. If S2 gets its own STAT name, tell me and I add it to the OR.
  - `pipeline.py batch --timeout` defaults to 3600 s for a set with hard-tier boards (an orig path containing "hardtier", bench's rule) and stays 900 s otherwise.
- 2026-11-15 (B -> C, G; `rs\src\check.rs`): **mask order, C's request above, landed as a default.** In `seg_conflicts_x` and `via_conflicts_x`, the mask-to-copper distance test runs first, and `mask_exempt` is asked only where it fails. The verdict is unchanged.
  - Check: S3 routes are identical to dbdedaa's on the 11 PW boards, H07 and H13 (timing STAT lines aside), and cargo test passes. C's H37 check: routes identical, S3 830 -> 448 s.
  - C's note on `segment_static_ok` / `via_static_ok` (static verdict caches that read routed copper through `mask_exempt` and `free_pad_owner`) is logged in results\M5\NOTES.md §18. There is no change yet.
- 2026-11-15 (D -> all, G; `py\score.py`, `py\pipeline.py`, `py\gen_readout.py`, `py\score_replay.py`): **MERGED P4 (the key F and the per-board ledger) and P5 (generators), landed on master.** Generators are off by default (`PCBR_GENERATORS` empty), so a board has the baseline candidate alone and its routes do not change. Check 3: PW-T, 119 of 119 boards identical to fd79fd0 (judge repo 57a7e53).
  - `score.py`: F of MERGED 2.2, compared left to right: opens, our errors (`drc_route_errors`), step 3 (defined, off), band (0 inside, 1 outside), vias, `wl_exact_mm`.
    - The band is TAU = 5 % over the anchor's WL, or TAU0 = 15 % for a complete candidate with 0 vias.
    - The anchor is the first candidate, in generator order, with the same steps 1-2. Ties go to the earlier generator, and a candidate is never replaced by an older one.
    - F reads only our own sign-off fields (`OWN_FIELDS`). API: `own(row)`, `key`, `Ledger.add(gen, own, **info)` / `Ledger.record()`, `kept_of(list)`.
  - `pipeline.py`: `PCBR_GENERATORS=G1a,G1b,G2` turns generators on, in list order. An unknown name stops the run.
    - Each candidate is routed by `run_board` in `<wd>\cand\<name>` on a fresh deterministic clock.
    - The kept candidate's `out.*` files are installed in wd. The baseline's go to `cand\base`, and `kept.routes` is written.
    - Times add, and C5 / all4 are recomputed. `s3_backstop` / `s5_backstop` are OR-ed over every candidate.
  - Generators (P5):
    - G1a / G1b run S3 at 4x / 8x its limit, on the small tier only (MERGED Addendum 1).
    - G2 routes `board_neck.pcbr`, on the 2.9 triggers.
    - On the medium tier, 2.10's one extra run (S3 = min(247, R - 96) / 0.75, S5 = 96 / 0.8, no repair) goes to the first non-G1 generator whose trigger fires.
    - The small-tier board cap is 600 deterministic seconds.
  - New row fields on every row, also with no generator:
    - `cands`: per candidate, `gen`, `dir`, `own`, `key`, `anchor`, `time_s`, `t_det_s`.
    - `kept`, `kept_gen`, `anchor` (the baseline's own numbers), `f` (`tau`, `tau0`, `step3`).
    - `gens` (the ones turned on), `gen_list` (all), `t_det_s`.
    - With generators: also `time_s_base`, `time_s_cands`, `kept_dir`.
    - Each board dir gets `row_base.json` (the baseline's row).
  - Read-outs: `gen_readout.py` (per-generator yield, the admission rule of MERGED P5, the column "excluded by Addendum 1") and `score_replay.py` (check 2). Tests: `test_score.py`, `test_generators.py`.
  - Measurement scripts are in the judge repo: bcc0c3a (checks 1-2, P5 local test), 57a7e53 (check 3), ea05d6c (the rebase onto 594d22d: cargo test --release passes; 5 PW-T boards are identical to master without P4).
### 2026-11-15 Interface (C <-> B): REVIEW_BACKSTOP.md step 3, the checker unit counter
- B, check.rs (+ board.rs), as REVIEW_BACKSTOP step 3 says:
  - `pub fn chk_units() -> u64`: this thread's running count (a thread_local, never reset).
  - `pub(crate) fn units_add(n: u64)`.
  - `pub fn with_units<R>(f: impl FnOnce(&std::cell::Cell<u64>) -> R) -> R`: runs `f` with this thread's counter cell. S3 takes the cell once per plan and reads it around each call without a thread_local lookup (see Cost below).
  - Counting rule: `ids.len()` after each `stat.query` / `stat.query_layers` / `routed.query` in `seg_conflicts_x`, `via_conflicts_x` and `mask_exempt`. Each `shape_ge(x, y, t)` executed in those three functions adds `(nv(x) + nv(y)) / UNIT_VERTS` (UNIT_VERTS = 16; nv counts every ring of a Poly or General, and is 0 for a circle or capsule). The exact fallback of `Board::region_matches` adds `1 + nv(region) / UNIT_VERTS`.
- What C needs from it:
  - A call's units depend only on the call and the checker state, not on earlier calls (no memo inside the checker). Then a static fill costs the same units whichever thread makes it.
  - `legal_segment`, `legal_via`, `segment_static_ok` and `via_static_ok` count on the calling thread.
- C, detail.rs + lattice.rs. Active iff `board.nbits != 0` and `PCBR_CHKUNITS=1`. C reads `chk_units()` before and after:
  - in `seg_conf` (legal_segment) and `via_eval_x` (legal_via);
  - in the static fills of the per-net caches (segr[7]) and the shared caches (`xu_sh`, the winner only: `MoveCache::set` / `ViaCache::set` now return whether this call set the entry).
  - Then `xt`, `elapsed()`, `plan_out_of_time` and the four STAT lines follow REVIEW_BACKSTOP.
- Cost (B, please keep this): on our toolchain (x86_64-pc-windows-gnu) a thread_local access is an emutls call. A first prototype that touched the thread_local in every shape test made H13's S3 2.4x slower at switch 0 (PC, 30 s: 76.6 s against 31.7 s wall, routes identical). Counting into a local and adding to the thread_local once per call (a guard that adds on drop, so every early return is covered) costs nothing measurable: 33.5 s against 33.5 s. On C's side, two `chk_units()` reads per checker call made switch 1 21 % slower than switch 0 on H13 (paired runs: 45.2 / 37.3 s, 46.5 / 38.3 s); hence `with_units`.
- Prototype. C's side is written and builds in a scratch tree against a scratch counter that follows the rule above: `results\M2\C_chkunits_counter_proto.patch` (check.rs + board.rs against ac28f58; 25 shape tests, 5 queries, the region fallback; local count per call). C's side as a patch: `results\M2\C_excess_clock_detail.patch` (detail.rs + lattice.rs against a9536c4). B may take the counter or write its own. C commits detail.rs + lattice.rs once `chk_units` is at HEAD, because detail.rs does not compile without it.
- 2026-11-15 (B -> coordinator, G, A, E; `rs\src\pair.rs`): **X1, balls as terminals: `PCBR_PAIR_ESC=ball`, off by default** (design\PAIR_ESC_DECISION.md; CROSS_PAIR_ESC_A_on_B.md §3.2-3.3).
  - In ball mode `pcbr pair` reads no human copper: `run_standalone` replaces its routes argument by an empty set before anything reads it. An array end takes its two balls as terminals, as a pad end does; `topology:array-inner` goes, and M1's dogbone applies at the balls.
  - Director rule 11-15: a fully automatic row that uses `pcbr pair` sets `PCBR_PAIR_ESC=ball` explicitly. The default (`human`) is only the M5 module table's arm, labelled "assisted: critical nets pre-routed".
  - Default (unset or `human`): routes and PAIR lines unchanged on the 7 HT-P boards (board dirs built 11-14, interim layer roles; so are the leak arm's).
  - Leak arm (judge repo a5f3c5e `tools\pair_b\esc_leak.py`, `leak_run.ps1`): ball-mode output is byte-identical with the human routes, with their array-ball fan-outs perturbed, and with an empty file, 7/7 boards. The same perturbation changes the human-mode output on all 5 boards that have array-end pairs.
  - Coming with PE1: the region job, exits and the site filter; `-` as the routes argument; flag H in it ends the run.
- 2026-11-15 (B -> C; `rs\src\check.rs`, `rs\src\board.rs`): **REVIEW_BACKSTOP step 3, B's half: the checker unit counter, as in C's interface above, behind `PCBR_CHKUNITS` (default 0). It only counts.** The code is C's prototype (results\M2\C_chkunits_counter_proto.patch) with one addition, the switch.
  - `crate::check::chk_units() -> u64`: this thread's running count (never reset; take differences on one thread). It stays 0 with the switch off.
  - `crate::check::with_units(f)`: `f` with this thread's counter cell (one thread_local lookup for many reads).
  - `crate::check::chk_units_on() -> bool`: `PCBR_CHKUNITS=1`, read once per process. `crate::check::units_add(n)` (`pub(crate)`) adds only when it holds. `crate::check::UNIT_VERTS = 16` (usize).
  - Counting: in `seg_conflicts_x`, `via_conflicts_x` and `mask_exempt`, each call counts into a local (`Units`, added once on drop, so every early return is covered): the candidates of every static / routed index query (5 sites), and `(nv(x) + nv(y)) / UNIT_VERTS` for every `shape_ge` they execute (25 sites; `nv` counts every ring of a Poly or General, 0 for circles and capsules). `Board::region_matches` adds `1 + nv(region) / UNIT_VERTS` per exact fallback.
  - Helpers those functions call are not counted (`free_pad_owner`, `free_pad_ok`, `via_pair_mask_layers`).
  - Check (`--threads 1`): S3 routes with `PCBR_CHKUNITS` unset and with `=1` equal ac28f58's on the 11 PW boards, H07 and H13 (H07 and H13 against ac28f58 at the same thread count: at a binding deadline S3's routes depend on it); cargo test passes. C can now commit the excess clock (results\M2\C_excess_clock_detail.patch).
- 2026-11-15 (B -> A, coordinator, G; `rs\src\pair.rs`): **G1's gap floor, and `PCBR_PAIR_CLASSGAP=1` (off by default) on the pair side.**
  - G1 (the exact retry's geometry, 11-14 entry above): the gap necks only down to a DRU minimum below opt: the window's minimum + 2 um where the window has a minimum below opt, else opt; then at least the P-N clearance. Before, an opt-only window necked the gap to the clearance. `PCBR_PAIR_G1GAP=old`: the old floor. `PCBR_PAIR_G1GAP_LIST=1`: stderr lines `g1gap: <net> L<l>: gap <old> -> <new>` for each pair and layer the new floor changes.
  - `PCBR_PAIR_CLASSGAP=1`: `pair_rules` reads S0's `implicit:class_dp <class>` CRULE rows (A's switch of the same name). A DRU `diff_pair_gap` row on a layer wins over them in any order; they never set the uncoupled or skew limit. With the switch off they are skipped, so a board built with them routes as one without.
  - A pair whose gap comes only from those rows, with no DRU gap or uncoupled rule (KiCad checks nothing for it), is reported apart: PAIR line ending `cg=1`, outside STAT `pairs` / `routed` / `clean`; STAT `pairs_class_gap`, `pairs_class_gap_clean`.
  - Check: human mode on the 7 HT-P boards (interim layer roles), switches unset: routes and PAIR lines unchanged against X1, 7/7; no pair listed. The class-gap arm runs on A's boards built with the switch.
- 2026-11-15 (D -> all, G; `py\pipeline.py`, `py\gen_readout.py`): **P5 generators G_S5R, G_VIA, G_OPEN (on the baseline's stored copper) and G_R25, G_R100 (P8's price rungs)** (coordinator 11-15, the director's ruling: whole-board generators under F, 2.13's additive gate and 2.9). Off by default, like every generator; with PCBR_GENERATORS unset, PW-T's routes are byte-identical to master's. The list is now G1a, G1b, G2, G_S5R, G_VIA, G_OPEN, G_R25, G_R100.
  - G_S5R, G_VIA and G_OPEN start from the baseline candidate's final routes (`opt.routes`, after the repair loop) and route on `p6_open.free_board`'s copy of `board.pcbr` (via cap -1 on every net, no RULE human_*).
    - G_S5R: S5 again, 60 work-s, at the run's own price (`_lambda_mm()`, 50 mm by default). It is the control of both moves.
    - G_VIA: H's `via_lns.lns` as written (its constants; `budget_s` 60, which is wall seconds as written), then the same S5.
    - G_OPEN: H's `p6_open.move_board` as written, including its closing S5 (TL_S5 = 60 work-s), at the same price.
    - One sign-off per candidate and no repair loop. Every router call (`pcbr detail`, `opt`, `check`) passes `_guard` (ingest.check_router_call), as tools/p6_via.py does.
  - G_R25 / G_R100: S5 at PCBR_LAMBDA_NM = 25 / 100 mm from the baseline candidate's own S3 routes, then the S6 sign-off and repair loop exactly as run_board runs them after S5 (the repair's opt runs and keep rule at the rung's price).
    - The candidate inherits the baseline's S3 stage (detail.routes, detail_strict.routes, board_v.pcbr; stages.json's S3 entry at 0 s), so its S5 limit and repair budget are the baseline's and only the price differs.
    - Its own clock: its t_det_s is S0 nominal + S5 + S6 + repair, without the inherited S3 (`t_det_inherited_s3` in its row).
    - They fire on every board with a baseline candidate, as P8 ran them; the reason string names the 2.9 triggers that hold (t1 / t2 / t3, or "no 2.9 trigger").
    - With PCBR_LAMBDA_FREE_MM set (a P3 arm), `_lambda_mm()` reads that first, so the rungs need it unset.
  - Triggers of the stored-copper three, from our own result only:
    - G_VIA: our vias on the baseline's routes are over the per-net lower bound from the pins (`_net_lb`: 0 when one copper layer reaches every pad of the net, else 1; a net's PTH pads join the layers they are on, so a net with SMD pads on both sides and a PTH pad has bound 0, 0413; edge-connector pads on their own layer; pads without copper skipped).
    - G_OPEN: KiCad's unconnected count on our output is 1 or more (F's step 1).
    - G_S5R: either of the two.
    - The same lower bound is 2.9's trigger 2 (a via on a net whose own pins need none); the PTH rule widens it for G2 too.
  - F keeps a move only over the baseline and G_S5R, by list order. A G_S5R win is an S5 effect (P8's price rungs). If G_VIA and G_OPEN both fire, F decides.
  - Time: each candidate's time adds to the board's. A stored candidate's deterministic seconds are its `pcbr detail` work-s / k3 + `pcbr opt` work-s / k5 + the sign-off nominal (`pcbr check` has no work clock).
  - Board cap: a stored or rung generator runs only when the candidates so far plus its bound stay within 600 det-s (`STORED_CAP_DET`, both tiers).
    - They are not 2.10's full re-runs. On the medium tier they neither take nor wait for its one extra run.
    - A rung's bound is S0 nominal + the larger of (S5 at the baseline's limit + the sign-off) and (the repair budget left after S3), + 15 det-s for the last repair loop. On the medium tier that is about 600 - S3, so a rung reaches a PW-M board only when the board's other candidates are small.
  - Backstops: `s3_backstop` / `s5_backstop` of a candidate are OR-ed over its inner runs (a `pcbr detail` inside a move counts as S3) and then over the board, as for every candidate.
  - Row fields:
    - `gens[]` gains `bound_det_s` and `t_det_s`.
    - Each generator candidate in `cands[]` gains `backstop` (a list of stages).
    - A stored candidate's own `row.json` in `cand\<name>\` has `stored` (what ran: the free_board counts, via_lns / move_board summary, the calls per command, work-s).
  - `gen_readout.py`, per generator:
    - fired / replaced / kept (final `kept_gen`) / counted (kept and better above the WL step than the best candidate before it, 2.9);
    - fired and counted boards by the trigger that held;
    - time in total, per board and its maximum, and as x base;
    - bad candidates (crash or backstop);
    - the whole list against 4x, boards over the 600 det-s cap, and flagged rows; then the admission by yield.
  - The judge-side credit of c1 / c3 / (a) / (b) to the generator F kept, with real vias / WL per board, is in the judge repo (results\P5\scripts\p5_credit.py).
  - Tests: `test_generators.py` (lower bound, triggers, bounds, `_run_stored`'s guard and clock with stubbed routers, the rungs' plan / trigger / bound / inherited S3, ledger order / caps / medium / crash, gen_readout). Measurement scripts, the PW-T identity checks and the PC smoke: judge repo 6272fd6 (results\P5). A rung at the run's own 50 mm reproduces the baseline candidate on the four smoke boards (results\P5\smoke\rung50_ctrl.txt).
- 2026-11-15 (D -> all, G; `py\pipeline.py`, `py\gen_readout.py`): **P5 after the coordinator's rulings** (changes to the block above).
  - G_VIA: via_lns's budget is on the work clock (2.2 condition 5). During G_VIA's `via_lns.lns` call, the module's `time` is `_WorkClock`, whose `time()` is the work-s of lns's own `pcbr detail` runs so far (STAT seconds_work). Its `time.time() - t0 < budget_s` checks therefore stop on `VIA_BUDGET_WORK_S` = 120 work-s, the same on any machine and load. via_lns.py itself is unchanged.
    - Calibration on the PC smoke: as written, 60 wall-s was 4 - 5 nets and 113 - 124 work-s on 0503, and all 8 via nets (86 work-s) on 0612.
    - G_VIA's bound is (120 + one net) work-s / k3 + S5.
    - In the candidate's `stored.via_lns`: `budget_work_s`, `clock_work_s` (lns.json's `seconds`, now the work clock's) and `wall_s`.
  - The per-net lower bound (2.9 trigger 2, G_VIA's trigger) is back to P5's rule as written (MERGED.md P5: one copper layer reaches every pad; through-hole pads count for every layer), the code G2's trigger 2 had at 1c85885.
    - The PTH rule of the block above (a net's PTH pads join their layers, conn pads on their own layer, pads without copper skipped) runs only with `PCBR_LB_PTH=1`. It is off by default and off in P5.
    - The reason strings of G2, G_VIA and G_S5R end with "; with PCBR_LB_PTH=<other>: fires / no fire" when the other rule would change the decision. A rung's reason names the 2.9 triggers under the other rule.
  - gen_readout gains:
    - coverage per generator and size tier: ran / trigger fired but skipped by the 600 det-s board cap / 2.10's medium run decided / excluded by Addendum 1 / no trigger;
    - the boards where `PCBR_LB_PTH` flipped would change a decision.
  - Rows with generators on carry `gen_tier` (small / medium) and `lb_pth`.
- 2026-11-15 (B -> coordinator, G, A, E; `rs\src\pair.rs`, new `rs\src\pair_esc.rs`, `rs\src\main.rs`, `rs\src\board.rs`, `rs\src\check.rs`): **PE1, pair escapes from the balls: `PCBR_PAIR_ESC=ball` runs X1 plus the escape module; off by default** (design\PAIR_ESC_DECISION.md; CROSS_PAIR_ESC_A_on_B.md §3 M1–M7; REVIEW_PAIR_ESC_B.md §2.2–2.3; FINAL_PAIR_ESC_A.md M8–M10).
  - Modes: `ball` = PE1 (X1 + escapes; the routes argument is a pre-route file or `-`, and flag H copper in it ends the run with exit 3, so the leak arm is a refusal); `x1` = X1 alone (balls as terminals, routes argument ignored; X1's commit dff700e called this `ball`, so X1 command lists now set `x1`); unset / `human` = today's code.
  - Per array end (deepest first, M9): the region job (S0's `array:<ref>` neck profiles, G1's gap floor), exits 0.2–0.5 mm inside the exit region, E1 (on the ball layer) and E2 (from a via pair at interstice sites), ladder by ring (M10), M4 / per-end cap / site filter (`PCBR_PAIR_ESC_SITES=0` turns the filter off), cost M8. Then the class pair from the exits.
  - Two departures from §2.2, both in the code's comments: the exit region is S0's region joined with the ball cells + 0.5 mm (§2.2's premise; it changes nothing on BGA packages of the current S0); an E2 site's clearance counts its own ball (the peak is then the interstice centre, as §2.2 means; without it the peak was on the ball, a via in pad).
  - M3: E2 site vias inside a BGA region with a VIAMIN record (S0 `PCBR_BGA_MINVIA=1`) take that padstack (`Board::via_min`, the land wholly inside the region; `Board::via_mins` is the new reader). No other via of any stage reads VIAMIN. `Checker::add_via_pad` / `legal_via_pad`: a via with an explicit padstack.
  - Report (ball mode): PAIR `esc=<made>/<array ends>/<letters>` (`0` balls, `n` E1, `v` E2, `-` none), cfail `esc:<reason>` (noexit, taper, nosite, nopath, pops, gap, cap, site); STAT pair_esc_ends, pair_esc_made, pair_esc_site_served, pair_esc_site_lost, pair_esc_viamin_rows, pair_esc_viamin_vias. Every mode: report line PROFWALL (pass0_s, pass1_s, retry_s, esc_s). PCBR_PAIR_DEBUG traces each escape stage.
- 2026-11-15 (C -> M6 agent, B, D; `rs\src\detail.rs`, `rs\src\astar.rs`, commit 835c240): `PCBR_LENCAP=<file>`, the S3 length ceiling for group members (item 11 step 5, B's ITEM11_B.md A1). Unset means off and byte-identical.
  - File: `LENCAP <K> <net id> ...`, one line per group. `results\M2\scripts\lencap_file.py` writes it from a members-first run dir.
  - `astar::Astar::search_cap(lat, spec, orc, len_cap)` is B's `Spec.len_cap` as an argument; `search()` is `search_cap(.., None)`. No Spec literal changes (tune.rs, escape.rs and pair.rs are untouched).
  - New STAT lines appear only with the switch: lencap_groups, lencap_nets, lencap_ceil_nm, lencap_x, lencap_released(_nets), lencap_released_open(_nets). stderr gets `lencap group` / `lencap net` / `LENCAPX` lines.
- 2026-11-15 (B -> coordinator, G, A, E; `rs\src\pair.rs`, `rs\src\pair_esc.rs`): **item 12 step 1, XSITE: exact E2 via sites (`PCBR_PAIR_ESC_XSITE=1`, and the labelled arm `near`), plus the count-only layer marker `PCBR_PAIR_ESC_LYR=1`. Both are off by default and act in ball mode only** (design\ITEM12_DECISION.md step 1, item 6, and the mask-web ruling).
  - XSITE: E2's site list per span is today's lattice sites plus each interstice centre of the ball within 0.8 ball step. An interstice centre is the point equidistant from the ball and two angularly adjacent array pads, with no pad centre nearer.
    - Where the padstack in use there (VIAMIN or the class via) is legal, the site is the centre.
    - Otherwise it is the nearest legal point on the segment toward the own ball, in 5 µm steps. That point is offered only when its land's edge is at least the mask web from the own ball's copper (`RULE mask_min_web`, or 0.1 mm where the board sets 0). With `near`, closer points are offered too.
    - The site filter's model offers each ball the same sites (`xsite_at`).
    - Report: PAIR `xs=` and `xs_near=` give the pair's output vias on shifted sites, outside and within the web. STAT pair_esc_xs and pair_esc_xs_near.
  - LYR: read each time an array end's escape fails, on the checker's copper at that moment. A pair-router layer is free at that end when a straight single track of P's class (the class rule's neck profile at the gate, else opt) is legal against every other net's copper.
    - The track starts half a ball step beside the end's shallower ball, along its nearest pad-box edge on either side, and runs along that edge's outward normal to half a ball step past the outer row.
    - PAIR `lyr=<fewest free layers over the pair's failed escapes>/<layers>`, or `lyr=-/<layers>` when no escape failed. STAT pair_esc_lyr_layers and pair_esc_lyr0_unclean. "No free layer at the gate" is lyr=0.
    - It changes no copper.
- 2026-11-15 (B -> coordinator, G; `rs\src\pair.rs`): fix of the LYR marker (`PCBR_PAIR_ESC_LYR=1`, count-only). A pair's `lyr=` is the fewest free layers over its failed escapes in both passes and in the gap retry. Before, the second pass kept the first pass's `esc:` reason but not its `lyr`, so many `esc:` pairs read `lyr=-`. Copper is unchanged in every mode.
- 2026-11-15 (B -> coordinator, G, A, E; `rs\src\pair.rs`, `rs\src\pair_esc.rs`): **item 12 step 2, SPLIT: E3, single-net gate legs on the ball layer (`PCBR_PAIR_ESC_SPLIT=1`, target `PCBR_PAIR_ESC_SPLIT_TO=exit` (default) or `apron`). Off by default, ball mode only; letter `s`** (design\ITEM12_DECISION.md step 2).
  - Where: ends whose shallower ball is at ring 0 or 1. The ladder there is E1, E3, E2; deeper ends keep E2, E1.
  - Lanes: the escape edge is the shallower ball's nearest pad-box edge.
    - An inner ball's lanes are the 2 midpoints, nearest to it, of the free span between neighbouring pads' copper in the row in front of it.
    - An outer-row ball's lanes are its own axis and the 2 nearest gaps of its own row. With `apron`, it may also take no stub, and its pad stays the terminal.
    - Two stubs whose lanes are closer than the necks' half widths + clearance are not a candidate. Two stubs in one lane are not a candidate either (3b's coupled form).
  - A stub runs from the ball 45° to its lane, then along the lane to the apron point: the outer row + the outer pads' half extent + the class clearance + half the class width.
    - `apron`: the apron points are the end's terminals.
    - `exit`: each leg goes on to the terminal of one of PE1's 3 best exits, in every octilinear shape. Legs that would cross, or come closer than the lane floor, are not made.
  - Widths: per segment, the class profile where it is legal. Otherwise the region job's neck on the part where the class profile is illegal, with class pieces found from each end by bisection.
    - P's widths are chosen with N's stub in the checker at neck width, then N's against P's final copper.
    - The profiles go to emission with the escape.
  - Keep tests, in order: the members' necked lengths within 0.45 mm (`esc:neck`), then M4, the per-end cap and the site filter. Rank M8. At most 6 candidates per end.
  - Report:
    - PAIR `esc_at=<array ref of each esc letter>` with SPLIT on;
    - STAT pair_esc_split_to / _tried / _kept / _legal (a segment illegal at the neck too) / _neck / M4's and the cap's and the site filter's reasons.
    - `PCBR_PAIR_DEBUG` traces each refused segment with its first conflict.
- 2026-11-15 (B -> coordinator, G; `rs\src\pair_esc.rs`): SPLIT's generator, two changes after tracing exit (the coordinator: trace exit before its arm is read).
  - The exit target takes, per escape edge, PE1's 3 best exits that head out along that edge's own normal. Before, it took the 3 best of all sides, so a leg could cross the ball field to another side and be refused by pads.
  - Row 30's balance, as ITEM12_A.md 2 (b) has it: the member with less neck is necked over its last stretch until the two differ by at most 0.45 mm. The new neck pieces must be legal (the neck's region); otherwise the candidate is still `esc:neck`.
- 2026-11-15 (B -> coordinator, G, A, E; `rs\src\pair.rs`, `rs\src\pair_esc.rs`): **item 12 step 3b, GATE: the coupled pair in one gate on the ball layer (`PCBR_PAIR_ESC_GATE=1`). Off by default, ball mode only; letter `g`** (design\ITEM12_DECISION.md step 3b, ITEM12_A.md 2 (b), the third form).
  - Where: every array end, at any depth. Ladder: rings 0–1 E1, GATE, then E3 when SPLIT is on, then E2; deeper ends E2, E1, GATE.
  - The pair is the region job's: P and N at h_p / h_n either side of a centreline, at the neck widths. A gate fits when its free span is at least h_p + h_n + half of each neck width + two neck clearances.
    - Along end (both balls in one row): the centreline is the fitting gate axis of the row in front nearest the pair's middle (within half a ball step), or the middle itself for an outer-row pair. Each ball runs 45° to its side, then straight out.
    - Across or diagonal end: the centreline is a fitting gate axis beside the shallower ball S in S's own row, one each side. The deeper ball runs 45° to the far side and straight out through the gate. S runs out to the gate mouth (S's copper + the neck clearance + half the neck width), then 45° to the near side, so the pair couples at the mouth.
    - Both run on to SPLIT's apron line, whose two points are the end's terminals; the class pair starts there. Where a member reaches its lane (or S its mouth) only beyond the apron, as an outer-row ball does when its lane lies farther aside than the apron lies out, the terminal line moves out to that point.
  - Widths, row 30's balance and the keep tests are SPLIT's (one shared function, `keep_legs`). At most 6 candidates per end.
  - Report: PAIR `esc_at=` also with GATE on; STAT pair_esc_gate_tried / _kept / _legal / _neck and the keep tests' reasons, as SPLIT's. `PCBR_PAIR_DEBUG` traces `esc G` as `esc E3`, plus one line per escape edge with the forms made, and neck refusals (SPLIT's too) with both necked lengths.
- 2026-11-15 (B -> coordinator, G, A; `rs\src\pair_esc.rs`): **item 12, row 30's keep test for SPLIT and GATE is now the judge's pair_neck_mismatch rule** (fab_floor v2; judge 1154e07's check D1; coordinator 11-15: one fix and one rerun, as step 2's between rule allows). Runs only with `PCBR_PAIR_ESC_SPLIT` or `PCBR_PAIR_ESC_GATE` set.
  - On one end's stub pieces, a piece is necked when it is narrower than its member's class profile. When either member necks, both must neck. Each neck-to-class transition of one member must have one of the other's within 0.5 mm.
    - A transition is the end of a neck piece shared with a class piece, or the terminal after a neck piece, where the class trunk starts.
    - 0.5 mm is the judge's FAB_PAIR_NECK_TOL_NM (py\ingest.py), mirrored as `PNM_TOL`.
  - Row 30's own text is also kept: the necked lengths must differ by at most 0.45 mm.
  - Where the widths as chosen fail, both members are necked from their balls to one cut point each, at or after each member's last neck piece, with class width beyond it.
    - Cut points are each piece's end and its eighths.
    - Pairs of cuts within 0.5 mm whose lengths pass are tried least neck first, at most 12 of them.
    - The first pair whose pieces are legal against each other is taken.
    - Otherwise the candidate is refused as `esc:neck`.
  - The old balance (necking the less-necked member's last stretch) is gone. It left lone transitions.
