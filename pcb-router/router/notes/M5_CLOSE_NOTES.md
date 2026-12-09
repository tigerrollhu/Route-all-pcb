# M5 skew closure (PCBR_PAIR_CLOSE=post): build and local measurements (Opus builder, 11-15)

Spec: design\TUNE_ROOM_DECISION.md §1, §4, §4a. Worktree `C:\Users\notin\pcb-route-data\wt\pair-close`, branch `pair-close` (from master a9536c4, local only). Local runs, pcbr's own verdict; clean = PAIR status=clean and open=0.

## 0. Setup and commands

- Build (worktree, own target dir): `cargo build --release -j 4 --offline` in `rs`, `CARGO_TARGET_DIR=<worktree>\rs\target`.
- Exes (copies): `C:\Users\notin\pcb-route-data\runs\pair\close\bin\`: `pcbr_base_a9536c4.exe` (master a9536c4, no change), `pcbr_d0.exe` (e089554).
- Runner (committed on pair-close): `py\m5_close_run.ps1 -Out <dir> -Jobs <board>|<exe>|<tag>|<K=V,...> -TL 0 [-Routes <file>]`.
  - `pcbr pair <board.pcbr> <routes> <out.routes> --report <txt> --time-limit 0` (no time limit, as runs\pair\m1\p1b and runs\pair\t0).
  - Default arm (label "assisted: critical nets pre-routed"): the board's human.routes. `-` arm: `-Routes C:\Users\notin\pcb-route-data\runs\pair\t0\empty.routes`.
  - Boards: `C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards\H37..H43_*`.
  - One process at a time, BelowNormal, OMP/BLAS/RAYON threads 1, starts only with free memory >= 6 GB; runs alongside other agents' jobs (coordinator 11-15). Each walls.txt line logs wall seconds, free GB at start and the other heavy processes (pcbr*, kicad-cli, KiCad python) at start and on average (60 s samples).
- Tallies (committed on pair-close): `py\m5_close_tally.py ident|gate|c0`, venv python.
- Baseline check of the 14 skew-only pairs (runs\pair\m1\p1b `_off`, default arm, 388 clean): 14 pairs with status dirty:unc0:skew1:gap0 and open=0; 12 coupled (fallbacks=0, astar=0), 2 on the uncoupled fallback (H41 and H42 25MHZ_OSC). Same as CROSS_TUNE_ROOM_B_on_A.md §1.4.

## 1. D0 (commit e089554): byte-identity against the base build

- Run dir `C:\Users\notin\pcb-route-data\runs\pair\close\d0_dflt`, tags `base` (a9536c4) and `d0` (e089554), default arm, the two back to back per board, started 01:42.
- `python py\m5_close_tally.py ident <d0_dflt> base <d0_dflt> d0`:

| board | routes lines differing | PAIR lines differing (without seconds=, tunerej=) |
|---|---|---|
| H37 | 0 | 0 |
| H38 | 0 | 0 |
| H39 | 0 | 0 |
| H41 | 0 | 0 |
| H42 | 0 | 0 |
| H43 | 0 | 0 |
| H40 | 0 | 0 |

- **7 / 7 identical.** Clean (pcbr) 388 / 476: H37 46, H38 67, H39 85, H40 85, H41 22, H42 36, H43 47.
- The base build also equals runs\pair\m1\p1b `_off` (93f3576 + VTERM unset) on 7 / 7 (ident p1b off against base).
- Walls (PC shared with 1–7 other heavy processes, coordinator's light-job rule): H40 base 662.8 s, d0 698.1 s; H37 238.3 / 206.6 s.

## 2. Gate T-M5-0 (default arm, D0 exe, the 12 coupled skew-only pairs)

`python py\m5_close_tally.py gate <d0_dflt> d0`. tunerej = below_min / couple / legal / measure, per site (accordion: one gable position; bumps: one segment position).

| board | pair | tunerej | skew / tol (µm) | unc / unc_max (mm) |
|---|---|---|---|---|
| H37 | MGT_CLK1_P | 0/0/0/0 | 1444 / 254 | 4.731 / 5.0 |
| H37 | MGT_TX2_P | 0/0/0/0 | 704 / 260 | 3.436 / 5.0 |
| H37 | MGT_TX1_P | 7/2/0/0 | −939 / 260 | 4.106 / 5.0 |
| H39 | KR to SFI #1 CLK+ | 1/2/0/0 | 544 / 254 | 1.536 / 5.0 |
| H39 | KR to SFI #2 CLK+ | 1/0/0/0 | 637 / 254 | 1.557 / 5.0 |
| H39 | PCIe_{B2Bx4}.RX1+ | 160/0/0/1 | 625 / 127 | 4.512 / 5.43 |
| H39 | USBSS_1.TX+ | 0/0/0/1 | −612 / 127 | 9.348 / 9.6 |
| H39 | PCIe_{x2}.RX0+ | 0/0/0/1 | 537 / 127 | 5.960 / 5.97 |
| H39 | PCIe_{x2}.TX0+ | 0/0/0/1 | 495 / 127 | 5.235 / 5.58 |
| H41 | X710 PCIe CLK+ | 0/0/0/0 | −1573 / 254 | 2.878 / 5.0 |
| H42 | TB Controller REFCLK.+ | 68/0/0/1 | −785 / 254 | 4.018 / 5.0 |
| H43 | GTR_DP2_M2C_P | 164/1/0/1 | 420 / 127 | 2.477 / 5.0 |

(The two fallback pairs, H41 and H42 25MHZ_OSC, are 0/0/0/0.) H40 has no skew-only pair in the baseline.

- below_min > 0 on **6 of 12** (line: ≥ 8). Ends rej_legal at every site (legal > 0, below_min = 0, couple = 0): **0 of 12** (stop line: ≥ 8). Neither line is met.
- The 6 without below_min: tunerej 0/0/0/1 on H39 USBSS_1.TX, PCIe_{x2}.RX0, PCIe_{x2}.TX0 (accordion's coupled pass does not start: 0.9 × room under one gable's base cost; the bump was built and refused by the measure); 0/0/0/0 on H37 MGT_CLK1, MGT_TX2, H41 CLK+ (no site of either device tested).
- Sent to the coordinator 02:18. **Gate not met (6 / 12).** Coordinator's call (11-15): build the closure and run C0; C0's own go / kill lines decide.

## 3. Closure (commit d8b0d8f), C0 driver (b9b2585)

- Exe `runs\pair\close\bin\pcbr_close_d8b0d8f.exe`. Driver: `py\m5_close_c0.ps1 -Exe <exe> -Root C:\Users\notin\pcb-route-data\runs\pair\close` (off then on per board, default arm into `c0_dflt`, `-` arm into `c0_dash`; then trace runs into `trace`). Started 02:39.
- Tally: `python py\m5_close_tally.py c0 <c0_dflt|c0_dash> off on`; off-arm identity: `ident <d0_dflt> base <c0_dflt> off`.
- C0 ran on the coordinator's call (gate not met, 6 / 12). Done 04:26 (both arms, 28 runs).

### 3.1 C0 result (pcbr's verdict; clean = status clean and open = 0)

| board | default arm (assisted: critical nets pre-routed) off → on | `-` arm (empty routes file) off → on |
|---|---|---|
| H37 | 46 → 47 | 27 → 28 |
| H38 | 67 → 67 | 16 → 16 |
| H39 | 85 → 88 | 73 → 77 |
| H40 | 85 → 85 | 85 → 85 |
| H41 | 22 → 22 | 11 → 11 |
| H42 | 36 → 37 | 8 → 9 |
| H43 | 47 → 48 | 47 → 48 |
| **total** | **388 → 394 (+6), lost 0** | **267 → 274 (+7), lost 0** |

- **Read against the lines as written: go is ≥ +3 on each arm with 0 lost on both. Default +6, `-` +7, 0 lost on both: GO.** (Kill < +2 on both: no.) Next per §1: one judged box run of the default arm (G); the default stays off until then.
- Gained, default arm: H37 FPGA/MGT_TX1_P (close=1/0/2/0), H39 KR to SFI #1 CLK+ and #2 CLK+ (1/0/1/0 each), H39 PCIe_{B2Bx4}.RX1+ (1/0/1/0), H42 TB Controller REFCLK.+ (1/0/1/0), H43 USB GTR_DP2_M2C_P (1/0/1/0).
- Gained, `-` arm: H37 TS-USB4 M2_PER0_P (1/0/2/0), H39 KR to SFI #1 and #2 CLK+, PCIe_{B2Bx4}.TX2+, Backplane PCIe_{x2}.RX0+, H42 REFCLK.+, H43 GTR_DP2_M2C_P (1/0/1/0 each).
- Every kept pair was closed by gables on coupled runs (G); no F-site gable and no triangle was kept.
- close= reasons over the pairs tried: default 14 tried: kept 6, budget 3, nosite:legal 5; `-` 10 tried: kept 7, budget 3.
- Triggers: nosite 5 (default) and 0 (`-`), under 6 on both (no band in P3); budget 3 and 3; tried pairs with closeruns=0 (no straight non-F run long enough for a gable): 5 (default: H37 MGT_CLK1, MGT_TX2, H41 25MHZ_OSC, CLK+, H42 25MHZ_OSC) and 0 (`-`).

### 3.2 Guards

- Switch off against the base build a9536c4 (default arm, `ident <d0_dflt> base <c0_dflt> off`): routes and PAIR lines identical on 7 / 7. The `-` arm's off routes equal runs\pair\t0 (6ab3252) on 7 / 7 (PAIR lines differ only in fields added since, vt= etc.).
- close=0 lines against the off arm's (without seconds=, tunerej=, close=, closeruns=): 0 differing on 7 / 7 on both arms. Track and via records of every net outside the kept pairs: identical to the off arm's on 7 / 7, both arms.
- Width proxy for impedance_neck (PC, no judge): the kept pairs' tracks carry no (layer, width) the off arm's tracks of the same nets lack (0 new on every changed board). The judge's impedance_neck is read in the box run.
- Walls (s), off → on, PC shared (other heavy processes at start / average while running, from walls.txt):

| board | default arm | `-` arm | load |
|---|---|---|---|
| H40 | 642.7 → 590.4 | 591.3 → 634.5 | 5–7 / 4.4–5.3 |
| H38 | 82.3 → 87.8 | 105.8 → 109.5 | 5–7 / 6–7 |
| H37 | 287.6 → 243.1 | 159.2 → 154.2 | 6–7 / 6.5–7 |

  - All ≤ 900 s. H40 pair seconds (RESULT) on / off: default 590.3 / 642.6 = 0.92; `-` 634.2 / 591.2 = 1.07 (over 1.05). H40 has no pair the closure tries on either arm, and the search work counters (PROF run_calls, run_miss, via_calls, via_miss, searches, pops) are equal off and on for H40, H38 and H37 on both arms, so the difference is PC load. **Provisional** (coordinator 11-15): re-measured on the box in the judged rerun.

### 3.3 The 12 coupled skew-only pairs of the gate, by group (default arm)

- **The 6 below_min pairs: 6 / 6 closed and clean**, each by G gables under the old 2 w floor: H37 MGT_TX1 (2 gables, skew −939 → 45 µm, unc 4.106 → 4.914 / 5.0 mm), H39 KR to SFI #1 CLK+ (544 → 63), #2 CLK+ (637 → 64), PCIe_{B2Bx4}.RX1+ (625 → 32), H42 REFCLK.+ (−785 → −64), H43 GTR_DP2_M2C_P (420 → 32).
- **The 3 with uncoupled room under one gable's base: 0 / 3, all `budget`.** The ⌈w/2⌉ leg does not change the gable's base: f·u ≈ pitch = w + max(clr, w) = 2 w here (clr 0.125 mm < w). Base + 2 µm against room:
  - USBSS_1.TX+: w 0.159 / 0.185 mm, base 0.320 / 0.372 mm, room 0.252 mm (closeruns 18);
  - PCIe_{x2}.RX0+: w 0.202 mm, base 0.406 mm, room 0.010 mm (closeruns 11);
  - PCIe_{x2}.TX0+: w 0.178 / 0.202 mm, base 0.358 / 0.406 mm, room 0.345 mm (closeruns 9).
  - Triangles on their coupled runs would cost 2.41 × need = 1.2–1.4 mm. There are straight coupled runs (closeruns 9–18); the budget is the limit, not a site.
- **The 3 with no site tested (tunerej 0/0/0/0):** trace in 3.4.

### 3.4 Trace for B (facts, no fix): why neither in-pass device tested a site

- tunerej counts refusals only. 0/0/0/0 means no site was refused, not that no device ran: `bumps` can place triangles on every segment that takes one and still return None when they add too little; that is not a refusal, and the measure is not reached.
- **H41 X710 PCIe CLK+** (trace runs\pair\close\trace\H41_clk.err; need 1.509 mm, room 1.910 mm × 0.9): the short track is one piece on L0 with 6 straight segments of 0.138, 0.511, 1.061, 0.544, 0.794 and 0.061 mm. One gable site needs f + hs + 2 ms = 4 × 0.404 mm = 1.616 mm of straight segment (pitch 0.404 mm), so `accordion` has no site in either pass. Triangles fit on the 1.061 and 0.794 mm diagonal segments only (the closure placed them: 0.175 + 0.064 mm), 0.24 mm against 1.51 mm needed, so `bumps` returns None without a refusal.
- **H37 MGT_CLK1_P** (trace runs\pair\close\trace\H37_mgt.err; need 1.381 mm, room 0.243 mm after × 0.9): short track pieces on L0 (0.326, 0.021, 0.184, 0.530, 0.521, 0.152 mm) and L3 (0.183, 0.352, 0.342 mm); longest 0.530 mm against a gable site of 4 × 0.382 = 1.526 mm (L0) or 4 × 0.296 = 1.183 mm (L3). The room is also under one gable's base (0.38 / 0.30 mm). The closure placed 1 triangle; nothing else fits.
- **H37 FPGA/MGT_TX2_P** (same trace; the kept route is the weighted one, need 0.639 mm, room 1.408 mm after × 0.9): L0 segments 0.070, 0.028, 0.388 (uncoupled) and 0.146, 1.480, 0.625, 0.222, 0.375, 0.773 mm (coupled); longest 1.480 mm (diagonal) against a site of 4 × 0.382 = 1.526 mm. The closure placed 3 triangles and ran out of segments.
- Common fact: on all three the short track has no straight segment as long as one gable site (f + hs + 2 ms, about 4 leg pitches, `accordion` and the closure alike), and the triangles that fit add too little (H41 0.24 of 1.51 mm). The closure records them as `nosite:legal` with closeruns=0.

### 3.5 Files

- Runs: `C:\Users\notin\pcb-route-data\runs\pair\close\{d0_dflt,c0_dflt,c0_dash,trace}` (walls.txt with load per run).
- Commits on pair-close: e089554 (D0), b0da262 (run and tally scripts), d8b0d8f (closure), b9b2585 (C0 driver), all four in B's merge cb4c0af; c1d4568 (the tally's other-net check and this file's copy, notes\M5_CLOSE_NOTES.md), not in master yet.
