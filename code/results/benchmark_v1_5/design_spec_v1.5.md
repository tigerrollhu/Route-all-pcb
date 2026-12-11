# Benchmark v1.5 Upgrade Design Specification (For Independent Peer Review)

## Empirical Baseline Summary (`benchmark_v1.4plus`, 132 admitted boards)
- `CP=100%`: 127/132 (96.2%); 5 non-Gold admitted (`Tier2-Silver`: 2, `Tier3-OpenReal`: 3), 25 `Quarantine`, 6 `PendingConfirmation`.
- `Core-HS-Pass`: 20/132 (15.2%); `Strict-HS-Pass`: **0/132 (0%)**.
- 42 boards have `Core-Coverage < 80%`.
- `package_ps`: 0/132 non-zero.

## Pillar 1: Task Generation Fixes (42 Low Core-Coverage Boards)
- **1A (~26 boards — `intent.unique()` false-drop & stale v1.1/v1.3 tasks)**:
  - Empirical evidence: On 6 sampled boards (`63_FuzzyDuck`, `03_Icepi-SBC`, `05_WREN-VME`, `H32`, `12_qsbc-zero`, `73_Oscope`), ~85% of `nonunique_endpoint_path` are actually unique now under current `board.py`, because `v1.4` fixed `board.py` without regenerating `task.json`. On the remaining ~15% (e.g., `03_Icepi-SBC` `/DDR3/CLK+`), `auto_gen_tasks.py:endpoints()` drops the *only* `(controller, DRAM)` endpoint pair due to a human copper loop, cascading to missing `Pair-Skew` + all 20–35 `CA-Mar` rules.
  - **Proposal 1A**: In `endpoints()` and `bga()`, group candidate pin pairs by `(identity[a], identity[b])` and ONLY use `intent.unique()` to disambiguate when `len(options) > 1`. Never drop an unambiguous single `(device_a, device_b)` endpoint pair due to a human copper loop. Regenerate `task.json` for all boards using current `board.py`. For fly-by nets with `1 driver + 1 DRAM + 1 term` (`len(pins)==3`), emit the deterministic 1-load fly-by topology even if `intent.flyby()` returns `None` due to a human loop.
- **1B (~6-8 boards — Diff-pair naming & DDR namespace matching)**:
  - Fix `split_pair()`, `find_pairs()`, `ddr_role()`, `interface_match()` for:
    - `_B` bar suffix (`116_armory`, `149_armory`: `DRAM_SDQS0` / `DRAM_SDQS0_B`, `DRAM_SDCLK_0` / `DRAM_SDCLK_0_B`) — ONLY when matching bare base exists and no sibling `_A` channel exists (avoiding LPDDR4 channel `_A`/`_B` collision).
    - Double polarity markers (`114_TaishanPi`: `LPDDR4_DQS0P_A+` / `LPDDR4_DQS0N_A-`, `LPDDR4_CLKA_P`/`N`).
    - Infix KiCad negation `~{...}` (`73_Oscope`: `/memory/DDR_~{CK}`) and leading `*` (`74_Arctic-Video`: `*CK`).
    - `SDCK` prefix (`146_sam_board`) and bus prefix matching (`154_tessel-v2`: `/RAM/DDR2_CLK` vs `/RAM/A0`).
    - Inspect and fix `159_pcb` and `68_IIsiA7-Mini` root causes.
- **1C (5 boards — Single-ended DQS)**:
  - `146_sam_board`, `154_tessel-v2`, `70_AT91SAM9G25`, `155_slimarm_carambola`, `145_Wii_PCB` use single-ended DQS strobes. `metrics.py:reference_delay()` already supports single-ended string paths.
  - **Proposal 1C**: Register unpaired DQS nets in `self.dqs` as single-ended references for `DQ-Mar` (no `Pair-Skew`).
- **1D (5+ boards — Series damping resistors splitting DDR nets)**:
  - `161_a13board` (`RA*`), `158_mailbox` (`RM*`), `143_gc3` (`RA*`), `137_module` (`RN*`), `02_ScopeFun-V2` (`R174..`), `H27_Antmicro-LPDDR5-Testbed` (`R*`).
  - **Open Question 1D**: Should we implement **composite 2-segment series-path timing** (`delay(seg1) + delay(seg2)` across verified 2-pin `R*` or proven paired isolated resistor-pack channels — verifiable from pin-pair symmetry + matching DDR net names on both sides), OR exclude/scope resistor-pack split timing when internal pin pairing isn't provable from PCB alone? Please critique strictly!

## Pillar 2: High-Speed Metric Bug Fixes & 3-Layer Scoring System
**Iron rule**: Do NOT relax hard physical thresholds just to boost human pass rates. ONLY fix proven measurement bugs, and add transparent continuous/tiered metrics alongside strict gates.

- **Bug 2A (`SPC`/`Ref-Max` — 0/132 human pass)**:
  - Empirical findings on 4 boards:
    - `03_Icepi-SBC` (6/6) and `148_mainboard` (83/117): 0.30–0.40 mm merged antipads around 2–5 adjacent vias fail `Antipads.certify()` because KiCad's zone filler removes the unetchable acute copper cusp between touching circular antipads (`hausdorff = 0.04–0.13 mm > 0.015 mm`).
    - `148_mainboard` (9/117): dense 22-via BGA void fails `width = h.exterior.distance(metal) > limit` because `h.exterior` measures across the multi-via void.
    - `H03` (12/12): 0.27 mm fixed blank-board rule-area keepouts fail `hole_intersects_keepout`.
    - `06_USB-armory` (16/37): `SIGNAL_2` has solid `GND` on the OTHER adjacent stripline layer, while `auto_gen_tasks.py` picked the split `GND_POWER_2` plane.
  - **Proposal 2A**:
    1. Keep `micro_gap_max_mm = 1.0` mm strict.
    2. Fix `Antipads.certify()`: compute per-drill antipad clearance directly from each drill's own clearance limit (`metal.buffer(limit)`), and allow bounded morphological closing of touching antipads (`union.buffer(fillet_r).buffer(-fillet_r)` bounded by zone `min_thickness/2`) so KiCad's acute-cusp removal between adjacent vias is accepted while unexplained slots/splits/lobes are STILL strictly rejected!
    3. For stripline layers sandwiched between TWO adjacent solid planes, allow dual-adjacent reference planes (covered if either adjacent solid plane covers the trace), AND prefer full solid GND planes over fragmented split planes in `auto_gen_tasks.py`.
    4. **Open Question 2A**: For fixed blank-board keepouts `<= 1.0 mm` (like `H03`'s 0.27 mm connector impedance cutout), should they be exempted ONLY if they existed in the frozen blank board AND are `<= 1.0 mm` (or only under an SMD pad of the same net), OR kept as strict fails?

- **Bug 2B (`Pwr-W` — 121/132 fail, up to 7,271 violations)**:
  - Empirical finding: `05_WREN-VME`, `06_USB-armory`, `148_mainboard` have **0** narrow power tracks, yet `narrow_channels()` flags 2–507 violations SOLELY from fixed frozen power copper zones (thermal relief spokes, BGA via-field webs, fixed zone corners) that routers are FORBIDDEN to edit!
  - **Proposal 2B / Open Question 2B**: Keep strict checking on ALL routed power tracks (`track_width < min_mm` outside `pad_fanin_mm`). For fixed power zones, do NOT penalize narrow channels already present in the frozen blank board (`initial`). What is the safest anti-gaming way to check only *newly introduced* zone constrictions caused by the router's own vias (e.g., spatial/location-matched blank-board zone narrow-channel baseline vs checking only channels bounded by a submitted via's antipad)?

- **Bug 2C (`Dec-L` & `Dec-Via` — 2,952 `unverified` cap ends across 109/132 boards)**:
  - Empirical finding: 99/100 sampled `unverified` cap ends sit directly inside a same-layer copper zone pour of their own net (`0 mm` thin-trace inductance!), yet `power_v21.py` only traverses tracks (`g.adj`).
  - **Proposal 2C / Open Question 2C**: Recognize direct same-layer filled copper pour contact! When a cap pad directly touches a filled zone island of its net on the same layer:
    - If that zone island is a plane pour (>= plane area threshold) OR directly connects to an IC pad / landing via on that same island: how should `Dec-L` and `Dec-Via` score it without creating a router loophole? (Remember: routers CANNOT create or modify zones — zones are strictly fixed by `same_design()`!)

- **Bug 2D (`Topo-Pass` — 99/132 fail)**:
  - Empirical finding: On `106_udimm-ddr5-tester`, 48/48 failures are `0.000–0.036 mm` CAD track overhangs inside pads/vias (`ok &= all(i in used or g.edges[i].geom is None ...)` with 0 mm tolerance).
  - **Proposal 2D**: Exempt unused track tails ONLY when strictly contained inside the pad/via copper polygon of an allowed endpoint/via (not an arbitrary 0.5 mm threshold that could hide real stubs!).

- **Bug 2E (`UCL-Max`)**:
  - `auto_gen_tasks.py` collapses multi-layer diff-pair gaps into scalar `max(gaps.values())`. Fix by supporting per-layer `distance_mm` dict in `UCL-Max` (matching `Neck-L`'s `nominal_mm` dict).

- **3-Layer Scoring System (Zero Watering Down + High Discrimination)**:
  - **Layer 1 (Strict Binary Gates — retained unchanged in meaning)**: `CP`, `Core-HS-Pass`, `Strict-HS-Pass`.
  - **Layer 2 (Continuous Rule/Metric Compliance, 0–100)**:
    - `Core-RPR (%)` & `All-RPR (%)`: macro-averaged rule-level pass rate across applicable metrics (plus per-item pass rate for board-aggregate `XT-L`, `BOL`, `Dec-L`).
    - `HS-Quality (0–100)` & `CP-Gated-HS-Score (0–100)`: bounded smooth compliance score where unverified/unrouted rules score **0**, and `CP-Gated-HS-Score = (CP/100) * HS-Quality`. Please critique the exact penalty formula (e.g., per-metric score `0.5 * RPR + 0.5 * SeverityScore` or `mean_over_objects(1 if pass else exp(-excess/scale))` where unverified=0) to maximize discrimination & prevent gaming!
  - **Layer 3 (Relative-to-Human Parity)**: `Match/Beat-Human %` and `Human-Normalized HS Ratio`.
  - Explicitly record `timing_model_scope = "pcb_only_no_package_table"` (`package_ps = 0` on 132/132 boards).

## Pillar 3: Dataset Hygiene, Deduplication, Families, Stratification & Dev Subset
- **Near-duplicates & Families**:
  - `05_WREN-VME-V2-0` vs `H01_CERN-VME-WREN-KiCad9`: both 12L 6U VME WREN (`160.8x234.15` vs `160.18x233.52`, 1455 vs 1508 fp, re-annotated rev). Open Question: deduplicate `H01` into Quarantine/Excluded-Duplicate, or keep both under same `family_id`?
  - Tag all 132 boards with `family_id` (`usb_armory`, `hpm6880`, `antmicro_ddr5_tester`, `wren`, `marble`, `dc_scm`, `10gbe`, `orangecrab`, `tinycom`, `slimarm`, `mx2_ml2_mdw_kopflos`, etc.) and report both board-macro and family-macro aggregates.
- **5 Non-Gold admitted boards**:
  - `29_Artix7` (30 shorts, 9 opens, 84 DRV), `66_Sitina1` (9 shorts, 12 opens, 23 DRV), `H12_STM32H7` (516 DRV, 17 opens, 12/13 Esc-k fail) -> move to `Quarantine`.
  - Open Question: `83_Mega-Videl` (`Rout=100%`, 0 shorts, 6 minor clearance/annular DRV) & `67_Decktrix-MPU` (`Rout=99.43%`, 0 shorts, 5 opens, 3 hole_to_hole) -> keep both in `Tier2-Silver`, or move `67_Decktrix-MPU` (incomplete `Rout < 100%`) to `Quarantine` so every admitted board has a verified `Rout=100%` witness?
- **6 `PendingConfirmation` (`legacy_pro`)**: Move all 6 to `Quarantine` (`legacy_pro_missing_native_kicad_pro_rules`) so `PendingConfirmation = 0`.
- **Difficulty Stratification (`Easy` / `Medium` / `Hard`)**: Pure pre-routing input features (layers, net count, BGA pitch/ring depth, DDR gen/bytes, HS net count, pad density) — zero leakage from human scores.
- **Official Dev/Quick Subset**: ~18 boards (6 Easy, 6 Medium, 6 Hard), <=1 per `family_id`, covering all archetypes + `V-Stub`.

## Pillar 4: End-to-End Baseline Discrimination
On sealed `benchmark_v1.5`, run full `score_exam.py` pipeline for: (1) Human Reference (all admitted boards), (2) Blank/Unrouted baseline, (3) Controlled Degraded Human baselines (including a `CP=100%` HS-degraded variant + a partial/severely-degraded variant), and (4) Real autorouter if available.
