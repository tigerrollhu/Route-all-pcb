# fab_floor change log

This is the one place that says what each `FAB_FLOOR_VERSION` counted, and what each "v7, fix k" changed (final JUDGE_MERGED 7.1–7.5).
- Each entry gives:
  - the version and its date;
  - where the file is;
  - what changed in the count, and who ruled it;
  - the row fields whose meaning changed, and the rows that became stale;
  - the table labels judged with it.
- A new version gets a new entry in the same commit that changes `FAB_FLOOR_VERSION` (7.1). v7 is frozen: a v2 F7 fix keeps the number 7 and gets an entry "v7, fix k" (7.2).
- No row field carries the fix number (7.3). A row's fix is told from the judge pack of its set.
- K wrote this log on 11-17 and checked every line against git and the tarballs. `tools\fixtures\fflog` (FX-FFLOG) repeats those checks.
- Times are PT, from the commit dates and CAMPAIGN.md.

Under today's bench (`bench.stale_rows`, `l0_table.py`:33, X9), every row not judged by fab_floor v7 on landing inputs is stale. Read such a row only with the bench of the commit that judged it.

## v1
- **Date and where.** 11-14 21:21, judge 7c86795. Router side: afc269d (`bench.py`, 11-14 21:21).
- **What was counted.** This is criterion 2's first fab-floor check (user ruling 11-14, fab floor; MERGED.md 2.15 / P9).
  - fab_floor_width: a track narrower than the floor, which is 0.0889 mm, or 0.0762 mm in a BGA fan-out region.
  - fab_floor_clearance: from a kicad-cli DRC of a copy that carries only the floor clearance rules.
  - impedance_neck: a track of an impedance or diff-pair net that is narrower than its class or rule width.
  - The floor raised the designer's values (CONSTANTS row 20).
- **Row fields.** New: `fab_floor`, `fab_floor_by_type` {fab_floor_width, fab_floor_clearance, impedance_neck}, and `finer_than_human`, which is output only.
- **Table labels.** None found that cite v1 (searched CAMPAIGN.md and results\*.md).

## v2
- **Date and where.**
  - 11-14 23:11, judge 9f04c87. 9d69c1a (23:14) changes only the docstring of `tools/fab_floor.py`.
  - Router side: fd79fd0 (11-14 23:01).
  - The L0 pack holds v2 as uncommitted files. Its code packs fd79fd0-202611142309, f8a1aa4-L0-202611150747 and e4262d1-T2-202611151850 all have judge_git 7c86795 with ` M tools/fab_floor.py`. That file's sha256 is 411d90ca927ea14f797cf9fe08714f8527450f7ce6a21a9f6776f000fe93a905, which is 9f04c87's bytes.
  - The "head" arm of the judge A/Bs (judge a8d2baa) holds 9d69c1a's file (sha256 21871363…).
- **What changed in the count.** User-approved 11-14 evening: "designer values stand" (CONSTANTS rows 21–24).
  - There are four C2 types: fab_floor_width, impedance_neck, pair_neck_mismatch (new) and fab_floor_clearance.
  - Clearance is read from the text of a DRC that carries only the floor rules, counted as `actual < min(d, floor)`, with no tolerance (FABLE_QUEUE.md:126).
  - d is the larger of the two classes' clearances.
- **Row fields.** `fab_floor_by_type` gains pair_neck_mismatch. The other three types are counted by the amended rule, so v1 rows are stale.
- **Table labels.**
  - "L0, judge a8d2baa" (the L0 522; CAMPAIGN.md:339).
  - "L0 判分包，fab_floor v2" (L0, P3, P5, T2 and L1 rows; CAMPAIGN.md:492, :497; results\L1\L1_CHECK.md:77; results\LEAKWL\STEP3_CHECK\STEP3_CHECK.md:108).
  - P5 as reported outside: "L0 判分包（fab_floor v2）加 v7 的焊盘内过孔规则". L0_TABLE_v7 is this: v2 rows with v7's via_in_pad rule from a KiCad listing. It is not a v7 judging (CAMPAIGN.md:384–385, :497).

## v3
- **Date and where.** 11-15 02:46. Never committed. The tarball is `tools\fab_floor_history\judge_A_1115b.tar`:
  - tarball sha256 be8bb20399add175b913f4134712d782210b7eca598aca06dd7df27bec6261e2;
  - its `tools/fab_floor.py` sha256 4c90ad2843892cd52980f7b7c3e4a639d8e5ac70cd3e5edc3054cb4ca05eb3cc, `FAB_FLOOR_VERSION = 3`;
  - it holds three files: tools/fab_floor.py, harness/evaluate.py and router/py/bench.py, laid over a judge + router tree.
  - It is named in CAMPAIGN.md:311 (handoff_g\judge_A_1115b.tar, sha256 be8bb203…).
- **What changed in the count.**
  - Clearance is now taken from a kicad-cli DRC under the board's own `.kicad_pro` / `.kicad_dru` (`designer_project`, `clearance_drc`; CONSTANTS row 36). d is the clearance as KiCad resolves it from the board's rules. Unmakeable values are replaced by max(bmin, 0.0889 mm).
  - A track counts as necked only beyond neck_tol(cw).
  - impedance_neck may go down to a matched DRU rule's own min (fab_rule.class_dru_min_nm). Without one, a neck is allowed only in a BGA region.
  - pair_neck_mismatch compares the two members' necked lengths (tolerance 0.5 mm).
  - New C2 type via_below_class (director 11-14, PCBR_BGA_MINVIA).
  - pair_gap_neck is a disclosure column (coordinator 11-15).
- **Row fields.** `fab_floor_by_type` gains via_below_class (C2). New: pair_gap_neck and human_pair_gap_neck. fab_floor_clearance is now measured under the board's own rules.
- **Table labels.** No table. It was used for the HT-35 human positive control, 3 of 35 boards, 9d69c1a against the dev copy. That control stopped on via_below_class (CAMPAIGN.md:313).

## v4
v4 and "v4.1" both have `FAB_FLOOR_VERSION = 4`.
- **Date and where.** Never committed. There are two tarballs.
  - v4, 11-15 04:08: `tools\fab_floor_history\judge_A_1115c.tar`.
    - Tarball sha256 d003ca3ea9e76a3d11e1ca4151a6d0a92ef5b6a267deb7b2008ada3890505070; its `tools/fab_floor.py` sha256 e6774a41f8ca478bfb0a07c2dcc6e82cf529f2f316d1cd045a7308e209b339e5.
    - Named in CAMPAIGN.md:323. Its scripts are in judge a098b6c.
  - v4.1, 11-15 04:18: `tools\fab_floor_history\judge_A_1115d.tar`.
    - Tarball sha256 3adfa33a87d3b533c294085d7b02ce888ae2093bc8d92be8eba08b92ed7788d2; its `tools/fab_floor.py` sha256 ca9ba12133c1f805dfea30c07a6aa3e2cce40d796acd1dbee5baee6d0e9155d4.
    - Named in CAMPAIGN.md:326. The same sha256 is checked by `box/l0/abj_go.sh`:15.
  - Both lay tools/fab_floor.py, harness/evaluate.py, router/py/bench.py and results/S0_LAND/scripts over a tree. For the judge A/B, that tree was head = router 05a3269 + judge a8d2baa.
- **What changed in the count.**
  - v4, coordinator 11-15 03:04 (CAMPAIGN.md:313; user rule 11-14): via_below_class leaves C2 and becomes the router contract. all4 needs router_ok. A test proves the case is flagged (lk_viatest).
  - v4.1, coordinator 11-15, row 33 (CAMPAIGN.md:323): adds disclosure columns on the human side only. Verdicts are equal to v4's (CAMPAIGN.md:326).
- **Row fields.**
  - via_below_class moves from `fab_floor_by_type` to `router_contract`. The rows gain `router_contract_violations` and `router_contract_by_type`. human_via_below_class is new.
  - A v3 row's via_below_class is read as the contract's count (`bench.py` evaluate_row, "a row judged by fab_floor v3").
  - v4.1 adds human_impedance_neck and human_fab_by_type.
- **Table labels.**
  - v4: the router-contract test (H38), and the HT-35 positive control, head a8d2baa → dev (CAMPAIGN.md:323).
  - v4.1: the judge A/B on L0, recorded as "NOT PASSED" because L0's inputs are pre-landing (CAMPAIGN.md:336, :340). Its dev_d rows have fab_floor_version 4 (results\BOX_STATE.md:777).

## v5
- **Date and where.** 11-15 05:32. Never committed as `tools/fab_floor.py`. The tarball is `tools\fab_floor_history\judge_A_1115e.tar`:
  - tarball sha256 9965581e84f33af9e671b9343d055612893b1549236b7e49477f02061774e18f;
  - its `tools/fab_floor.py` sha256 b35d9d6a84231dd33e6eb8fe0158e4888445c7973003da1ad9c0c71786d19b45, `FAB_FLOOR_VERSION = 5`.
  - The same tarball is in git at results/ABJ_L1_1115e/judge_A_1115e.tar, first in 09b80ca (11-15 11:05). 5f84f7a (11:25) is the independent check of that A/B, results\ABJ_L1_1115e\ABJ_L1_CHECK.md.
- **What changed in the count.** Coordinator 11-15 (CAMPAIGN.md:336–339):
  - `fab_inputs` is landing or pre-landing, with `fab_inputs_missing`.
  - With the via block missing, via_below_class / human_via_below_class / router_contract are null ("not checked"), never 0.
  - "Not checked" fails all4.
  - On landing reports v5 equals v4.1 byte for byte (CAMPAIGN.md:341).
- **Row fields and stale rows.**
  - New: `fab_inputs`, `fab_inputs_missing`, `router_contract.checked`.
  - Under v5's evaluate_row, a row before v4 or on pre-landing inputs fails all4 with the cause "router contract not checked". This is why the banner was added (`l0_table.py` 5128537; CAMPAIGN.md:339).
- **Table labels.** The judge A/B on L1 (dev_e), checked independently (results\ABJ_L1_1115e, ABJ_L1_CHECK.md: "judge 1115e (fab_floor v5, dev_e)").

## v6
- **Date and where.** 11-15 07:39, judge e6a656a (package 1115f). Its parent edaa64c holds v2 (CAMPAIGN.md:368: "fab_floor 从 v2 直接到 v6"). f35e38b (08:41) carries the same file unchanged. Router side: 0c32de8.
- **What changed in the count.** Coordinator 11-15 06:03 (CAMPAIGN.md:350): via_in_pad joins the router contract.
  - A via of ours whose copper overlaps a surface pad counts.
  - Exempt, and reported in their own columns: via_in_pad_pofv (a PCBR_VIP row's labelled packages) and via_in_pad_declared (the board file's declaration).
  - human_via_in_pad is a disclosure column.
- **Row fields and stale rows.** `router_contract` gains via_in_pad. A row judged before v6 reads "not checked (fab_floor before v6)".
- **Table labels.** No table. It was used for A's v5-to-v6 comparison on 7 boards (CAMPAIGN.md:365, :368).

## v7
- **Date and where.** 11-15 08:46, judge be03e3f (package 1115g). Its parent f35e38b holds v6. Router side: cfae244. Frozen by v2 §1.
  - The fab_floor.py in the listing package vip7_A_1115j is be03e3f's blob with CRLF line ends.
- **What changed in the count.** Coordinator 11-15 07:55 (CAMPAIGN.md:371, :381, :384).
  - via_in_pad counts type (ii) pads only (tools\vip_kind.py, read through tools\kpcb_lite.py, with the pad-offset fix).
  - Type (i), exposed or thermal pads of the via's own net, is the column via_in_pad_exposed.
  - Type (i) is never a failure, by the owner's ruling (RULES_FROZEN.md §4, 2026-11-16 13:19).
- **Row fields and stale rows.** New: via_in_pad_exposed, human_via_in_pad_exposed and human_via_in_pad_other. A v6 row's via_in_pad counts both types, so it reads "not checked (fab_floor before v7)".
- **Table labels.** Tables cite the judge pack with its fab_floor version (RULES_FROZEN §4, 12:47).
  - The HT-35 ROLES gate: tag 9c73490-202611151253, judge 839caa6 (CAMPAIGN.md:441).
  - F1 (tools\f1_fixture; CAMPAIGN.md:517).
  - T2R: "T2R, seed 1, fab_floor v7 full (judge 839caa6)" (CAMPAIGN.md:497, :587).
  - Rows judged with different fixes below are rows of different judge packs and are never pooled (7.2).

### v7, fix 1
- **Ruling and commits.** The first fix is the commit of the director's ruling 3, which JM 7.2 names.
  - Judge (link 1 and link 2):
    - 71906d8: crash-retry patches 01 and 02, cherry-picked from judgefix ba11b5d;
    - 01975c2: cherry-picked from judgefix e8d5ff2;
    - 8db10a7: patch 01's fixed version on `evaluate.fab_floor_check`.
  - Router (link 1 and link 2):
    - b3b1363, the link-1 part of judgefix 434b976, which carries the 13:19 wording at `bench.py`:47–48;
    - ff54d7f and 4e7d030, crash-retry patch 03 in `bench.augment`.
- **What changed.**
  - fab_floor's clearance DRC is the KiCad step fab_drc. After its last failed attempt, fab_floor writes `<out>.kicad_fail.json` and exits 76. The JSON gains `kicad_steps` (`fab_floor.py`:137–139, "No count and no other key changes").
  - fab_floor is an inner step: every fab_drc run comes back in the row's records (JM 2.2, 2.4, 2.5).
  - The X13 cap flag: fab_floor's `clearance_drc.capped` is now read from the one table, `evaluate.is_capped(type_totals(by_type), "clearance")`, which is true when clearance's total over its severity keys is ≥ 499.
    - At be03e3f it was true when "error:clearance" or "warning:clearance" was a key with ≥ 199 items.
  - The rule text in the output follows RULES_FROZEN §4 13:19, and `fab_floor.py`:136 points to this file.
- **Boards whose judged values moved.** None.
  - No count changes (`fab_floor.py`:137–139).
  - The cap flag goes into the row's `fab_floor.clearance_drc`.
    - Up to fix 5, no verdict read it.
    - From fix 5 on, `bench.evaluate_row` reads it (X1.5).
    - A move that follows from the flag's new rule is fix 5's move.
  - Corrected 11-17 by K, at the coordinator's word. The earlier text said that no verdict code read the flag, which stopped being true at fix 5.
- **Fresh check (7.2).** Pending, in J's integration review before the judging commit (coordinator 00:50 (c)).

### v7, fix 2
- **Ruling and commits.** RULES_GAPS 11-16 16:5x reading (iii); the director's ruling (a) of 11-16; coordinator's message 21; AUDIT_MERGED M69 cut.
  - Judge 5e001fa (`harness/ownpro.py`, link 1 and link 2).
  - Recipe: dc662a4 on link 1 and 531959f on link 2 (AUDIT_MERGED 5.4; coordinator 22:52).
  - Router ce4c741 (link 1 and link 2).
- **What changed.** On the seven boards with no `.kicad_pro` (H14, H15, H16, H17, H18, H22, H24), `bench.fab_floor` now writes `<out>/project/board.kicad_pro` from the pin's own.kicad_pro, byte for byte. fab_floor's clearance DRC runs under that file. Before, `bench.fab_floor` passed no `--project` on these boards, so fab_floor read the project file beside the routed board (`fab_floor.py`:840).
- **Boards whose judged values moved.** Only those seven boards can move, in fab_floor_clearance, in either direction. The board's own classes replace KiCad's defaults. Not measured; no scored row under a pin existed when this entry was written.
- **Fresh check (7.2).** Pending, in J's integration review.

### v7, fix 3
- **Ruling and commits.** AUDIT_MERGED M44 D, J-A-03; final JM 1.2, 1.10 ("a via is exempt only under the board file's own declaration pinned in 1.2"), 5.8.
  - Judge 8d054fa (link 1) and f03b0f5 (link 2).
  - Router 064825a (link 1) and e8632bf (link 2).
- **What changed.** Under a pin, via_in_pad_declared reads the pin's declaration (`--vip-decl`, the pin job's from the board file). It no longer reads the router report's. The output records via_in_pad_block, via_in_pad_report and via_in_pad_pin.
- **Boards whose judged values moved.** Only a row whose router report declares differently from the pin can move:
  - a wider report declaration than the pin's means fewer exemptions, which is harder for our arm;
  - a narrower one is easier.
  - No scored row under a pin existed when this entry was written (JUDGE_FIX_BUILD_LOG item 20).
- **Fresh check (7.2).** Pending, in J's integration review (coordinator 00:50 (c)).

### v7, fix 4
- **Ruling and commits.** AUDIT_MERGED M48 / M53; final JM 1.4, 1.5 (P2: a row must pass against both builds), 1.8, 1.11, 2.4.
  - Judge k1 3f8305a: link 1 721fcdf, link 2 5a2256a. Router k1 2d15a73: link 1 cb5e24a, link 2 0144ff4. Fixtures: FX-M48J k1 a109f82 (link 1 27736e0, link 2 4fc0873), test_m48m53 k1 6ea99e0 (link 1 3aea85c, link 2 ab71f07). Picked by J, 11-17.
- **What changed.**
  - On a board the pin marks "reference unstable", fab_floor runs a second time as its own KiCad step, fab_floor.build2. It reads the pinned `ingest_report.build2.json` and writes `fab_floor_build2` / `fab_floor_by_type_build2`.
  - C2 must hold against build 1 and against build 2, and against each register set (with build 1's fab output).
  - C3's human length is min(wl_ref_trim_mm, wl_ref_trim_kicad_mm) per set.
  - "Reference unstable, one build" means no C2 and no C3.
- **Boards whose judged values moved.** Boards marked "reference unstable", and boards with register sets. Every move makes a pass harder or leaves it unchanged, because a verdict is the AND over the sets. No scored row under a pin existed when this entry was written.
- **Fresh check (7.2).** Pending, in J's integration review.

### v7, fix 5
- **Ruling and commits.** Final JM X1.5, third bullet ("fab_floor's own clearance list is decided the same way: capped with a counted hit, the type fails; capped with no counted hit, it is 'capped, not comparable'"). X13 (:554: "It takes the one table, and the bench reads the flag"). The coordinator ordered it on 11-17 (K's line K-L14).
  - Router k1 79dab86 (`bench.py`). The fixture is router k1 ab30319 (test_fabcap).
  - Link 1 71b32cd, link 2 678ba35; the fixture link 1 dd88913, link 2 9dc45a0. Picked by J, 11-17.
- **What changed.**
  - `bench.evaluate_row` now reads fab_floor's own clearance cap flag, the set's `clearance_drc.capped`. The flag comes from `fab_floor_build2` for build 2, and from the row's `fab_floor` for build 1 and the register sets.
  - If the list is capped and fab_floor_clearance is 0, fab_floor_clearance is "capped, not comparable", and C2 fails with that named cause.
  - If the list is capped with counted hits, it fails as counted (unchanged).
  - Without a `clearance_drc` record, nothing changes.
- **Boards whose judged values moved.**
  - Rows can move only toward a C2 failure for our arm: those whose fab_floor clearance list reached the limit of 499 (X13, total over severity keys) with no hit counted below the floor.
  - No scored row under a pin existed when this entry was written.
- **Fresh check (7.2).** Pending, in J's integration review.

### v7, user ruling 11-20 (via-in-pad no-fit)
- **Ruling and commits.** User ruling 11-20, relayed by the director: via-in-pad 「只在放不下时允许」, allowed only where it does not fit. This is a user ruling, not a v2 F7 fix. The one definition is `design\VIP_NOFIT_RULE_20261120.md`; this entry implements its sections 1–5 (section 6 is the router's).
  - Judge: branch `judge_vip_1120`, one commit on link 2's 5c21ba5: `tools/fab_floor.py`, the new `tools/vip_nofit.py` and the fixture `tools/fixtures/vipnofit` (FX-VIPNOFIT).
  - Router: none in this commit (the switch `PCBR_VIP=nofit` is the spec's section 6).
- **What changed.**
  - The judge computes its own no-fit list (`vip_nofit.board_table`): a BGA package (`fab_bga_regions`) is on it when no floor-via candidate (the signal classes' through padstacks, and the minimum padstack through ingest's fab gate, with the DRU via minimums that apply in the ball box) fits at any cell site with the copper margin dist − D/2 − c ≥ 0 and the hole margin dist − d/2 − h ≥ 0. It never reads the router's list.
  - Its inputs are the ORIGINAL board file's pads, setup, rule areas and courtyards, and the rules of the board's own project file (own.kicad_pro on the seven boards that have none), the file the judge's clearance DRC loads (the `--project` stem: its `.kicad_pro` setup minimums and net classes, its `.kicad_dru`). A net class the project does not define takes the project's Default, floored at the board's minimum clearance; with no classes in the project, the judge report's `class_clearance_nm`. On D2 this differs from `class_clearance_nm` on H11 only (0.1 → 0.2 mm: a KiCad 5 board whose 0.1 mm classes live in the board file, while its own project file has Default 0.2 mm; director 11-20: one source, H11 at 0.2 mm, U1 and U3 stay listed). (As first committed in b005326 the pads, setup fallback and areas were read from the routed board; the review fix below reads the original.)
  - The ball grid is snapped in the package's own frame: S0's `pitch_nm` is in the footprint frame, and the lattice offset is the one most ball centres share. A staggered array (pitch [0.5, 0.865] mm) has no full cell and so is never on the list.
  - With the router's via-in-pad switch on (mode "nofit", or the old all-BGA `PCBR_VIP=1`), the router's POFV-labelled `bga_packages` must equal the judge's list. If they differ (or the judge's list could not be computed), `router_contract.checked` is false with why "via-in-pad no-fit lists differ: router-only [...], judge-only [...]", and no POFV exemption applies. If they are equal, a via whose overlapped pads all belong to listed packages counts as `via_in_pad_nofit`, never a failure.
  - `via_in_pad_pofv` is no longer given (always 0); its vias count as `via_in_pad_nofit` when their package is on the judge's list, else as before (type (ii), or type (i)).
  - Unchanged: `via_in_pad_declared` (the pin's declaration) and type (i) exposed pads.
  - New output, in `router_contract` and at the top level: `via_in_pad_nofit_judge` (the judge's list, its records and the fit table), `via_in_pad_nofit_router`, `via_in_pad_nofit_match`, `via_in_pad_nofit`, and the cost columns `via_in_pad_used` (= nofit + pofv + declared) and `process_tier` ("需要树脂塞孔 (filled and capped via-in-pad, POFV)" when `via_in_pad_used` > 0, else "standard"). `router_contract.via_in_pad_detail` gains the count `nofit`. The rule text `router_contract.rule` names the ruling and the spec.
  - `FAB_FLOOR_VERSION` stays 7: with the switch off every count is unchanged.
- **Boards whose judged values moved.** Only rows with the via-in-pad switch on.
  - A `PCBR_VIP=1` row (every BGA labelled) now fails the list check, and so all4 as "not checked", unless every BGA package of its board is on the judge's list.
  - A row with the switch off keeps every count and verdict; its output gains the disclosure keys only (checked by running the old and new code with `--no-drc` on stored routed boards and diffing the JSON).
  - No scored row with the switch on existed when this entry was written.
  - The judge's list on D2 (35 HT-35 boards, `ht35_e40588c_D2`): 17 of 82 BGA packages on 13 boards (H06 U2 U6, H07 U2, H11 U1 U3 U13, H12 U9 U31, H13 U7, H15 U1, H17 U1, H21 U3, H22 U3, H24 U1 U4, H31 U22, H42 U3).
- **Table labels.** None yet.
- **Fresh check (7.2).** Pending, in J's integration review. Done on the branch: the `--no-drc` identity on the 35 D2 boards (5c21ba5 against the branch: no difference outside the new keys, `router_contract.rule` and `via_in_pad_detail.nofit`); FX-VIPNOFIT 53, FX-VIPDECL 22 and FX-FFLOG 44 cases PASS.
- **Review fix (the Opus xhigh review of b005326; the spec's amendments A1–A7, 11-20 night).** One commit on b005326, same branch. `FAB_FLOOR_VERSION` stays 7.
  - A1, one rule source: unchanged reading (the project file the clearance DRC loads; H11 0.2 mm, director 11-20); the docs now say so (this entry, the docstrings).
  - A2, geometry source: the list reads the original board file (`--human`, as bench passes it; else the judge report's `pcb`): pads, footprints, rule areas, courtyards and the setup fallback. pcbnew loads it; kpcb_lite reads it as pcbnew writes it in the current format to a temporary file (settings not written), since kpcb_lite reads only the current format (H14's KiCad 5 file names its copper layers TOP_GND ...; legacy net-name escapes and overbars). Without it the list is "not computed" (with the switch on the row is not checked). The project defaults to the original's stem, never the routed board's. The arrays' pads are compared with the routed board's (`via_in_pad_nofit_judge.pads_vs_routed`); a listed array whose pads differ makes the list not computed. A net name kpcb_lite keeps with its file escape (`\\`) finds its class in the judge report.
  - A3, no net-kind split: c is the smallest clearance over all pairs of distinct ball nets (zones are never read; two no-net balls are distinct); the class padstacks are those of every class among the ball nets, Default when no ball has a net; the board-minimum padstack is always a candidate. A rule-area condition naming a copper zone is unclear.
  - A4: a pad's local clearance override (its own, else its footprint's; tools/kpcb_lite.py now reads both) is its clearance, max(override, board minimum clearance), ahead of net classes and DRU rules.
  - A5: an unclear DRU rule counts only by what it does after the gates: a clearance is compared after `designer_unset`'s floor; each via minimum's values (the forced one and each unclear one) are combined through the fab gate, and what the gate keeps is a candidate (an unclear smaller drill the gate drops as HDI-only is not used; a larger one that rescues a dropped minimum is). A layer the board does not have never matches (a layer clause or `existsOnLayer`); an area or courtyard the board does not have is false, as in KiCad.
  - A6, identity: a listed reference held by more than one footprint (original or routed board) makes the list not computed; the exemption matches pads by footprint (UUID on the routed board), not by the reference string (`via_in_pad_nofit_match.exempt_footprints`).
  - A7: margins are exact, read as integer nm rounded down (no half-to-even rounding of the distance); a margin fits exactly when that integer is ≥ 0.
  - Rule areas honour their holes (丙-5).
  - Left as is (乙-5, the strict direction): when any one DRU via rule is not plainly excluded, every `rule_padstacks` entry of the class is a candidate, those of plainly excluded rules included (more lenient than spec 2's "the DRU via rules that apply there"). The judge's list can only come out smaller than the spec's, so an exact router gets "lists differ" and is not checked; an exemption never widens. Also left: the area and courtyard tests are made at the ball-box centre only (丙-5's second half).
  - tools/valid.py 5.8d: an arm that declares `PCBR_VIP=nofit` needs every via_in_pad block with the switch on and mode "nofit"; `PCBR_VIP=1` as before (FX-VALID V310, V311).
  - Fixtures: FX-VIPNOFIT 75 cases (the review's probes P1–P6, the HDI mirror case, A2 wiring, A4, A6, A7, area holes, escaped net names), FX-VALID 211.
  - Switch-off identity on the 35 D2 boards (5c21ba5 against the fix, both `--no-drc` with `--human` the original, as bench passes it): no difference outside the new keys, `router_contract.rule` and `via_in_pad_detail.nofit`; `pads_vs_routed` identical on all 82 arrays.
  - The list on D2 is unchanged: the same 17 of 82 packages. Against b005326: no verdict and no c moved; 27 margins read 1 nm lower (A7 rounds down); 6 best-via sources changed on exact ties; H21 U2 / U10 now take their footprints' 0.0254 mm override, raised to the board minimum 0.1 mm (the class value), so their c is unchanged.
- **Follow-up to the review fix (the reviewer's re-check of 3d8610d: three latent 乙 in the fix, none with an effect on D2).** One more commit, same branch. `FAB_FLOOR_VERSION` stays 7.
  - 新乙-1: the exemption's footprints come from `nofit_footprints`: each listed reference must be exactly one footprint on the routed board, and its key (UUID) must occur on no other footprint; otherwise the list is "not computed" and nothing is exempt. A footprint sharing a listed footprint's UUID can no longer be exempt.
  - 新乙-2: KiCad's area functions also search the zones inside footprints, by name or by zone UUID. These are not read: a condition naming a footprint's zone, or any zone UUID, is unclear (A5: it counts only if it eases the fit, so it never grows the list), not false.
  - 新乙-3: every distinct value of an unclear via-minimum rule is combined (the cap of five values is gone); none is dropped.
  - The converted copy of the original (A2) is now kept as `vipnofit_original.kicad_pcb` in fab_floor's work dir, written again by each run and never removed, instead of a temporary directory removed after the read.
  - Fixtures: FX-VIPNOFIT 78 cases (one per fix).
  - D2 (35 boards, `--no-drc --human`): no difference against 5c21ba5 outside the new keys; against 3d8610d no array's verdict, margin or c moved; the list is the same 17 of 82.

### Link 2 only: MERGED.md Q1 1.3 (not a fix)
Judge 472825a (link 2). `evaluate.strict_project`, which fab_floor's clearance DRC calls, goes through harness/kpro.py's function: the board's `.kicad_pro` with `drc_exclusions` emptied. Link 1 keeps the earlier copy. This is the rule of the second look, judged by Q1's identity test. Link 1 rows and link 2 rows are rows of different judge packs (7.2).

## Checked against JM 7.5's draft table (K, 11-17)
- **v1, v2, v6, v7.** As drafted. Two additions:
  - v6: f35e38b carries the same file as e6a656a.
  - v2: the L0 pack's uncommitted file is 9f04c87's bytes (sha256 above).
- **v3.**
  - Draft: "tarball not identified (the reflog names `judge_A_1115c.tar`)".
  - Found: the v3 tarball is judge_A_1115b.tar (`FAB_FLOOR_VERSION = 3`). The reflog's judge_A_1115c.tar is v4 (G's A/B staging, `.git/logs/HEAD` line 85).
- **v4, v4.1.**
  - Draft: "tarball `judge_A_1115d` (commit 4f7a950 per the map, not verified)".
  - Found: v4 is judge_A_1115c.tar and v4.1 is judge_A_1115d.tar, both `FAB_FLOOR_VERSION = 4`. 4f7a950 is a BOX_STATE wording commit (11-15 13:04), not a package.
- **v5.**
  - Draft: "commit 5f84f7a per the map, not verified".
  - Found: the tarball was first committed in 09b80ca. 5f84f7a is the check of the A/B. Neither commit holds `tools/fab_floor.py` v5.
- **Source of the tarballs.** All four were found on the PC at `C:\Users\notin\AppData\Local\Temp\claude\58ce25655389f195\b18a01c6-f490-47d9-9e67-56e35fc84c3c\scratchpad\handoff_g\` and copied unchanged; the sha256 match CAMPAIGN.md's prefixes. None is "file lost".
