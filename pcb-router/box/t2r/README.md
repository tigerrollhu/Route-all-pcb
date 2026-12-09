# T2R on the box (G)

Spec: `design/FABFLOOR_LEAKWL_FABLE.md`. It holds the T2R tree, the lines, the error rule (48c1433) and the
one-environment rule (cb5d7f9). The tag is `9c73490-202611151253` (router 9c73490, judge 839caa6, fab_floor v7).

## Files
- `t2r_smoke.sh`: the smoke (done 11-16 05:07Z, run_set, one set per arm).
- `t2r_q.py`: a subset queue, by id prefix.
- `kicad_watch.sh`: logs every KiCad python step (ingest.py / signoff.py) with its pid, start time, load and cgroup GB.
- `t2r_valid.py`: the validity line and the record guards per row; `--v2` checks the v2 rejudge dirs.
- **`t2r_pool.py`**: the shared-pool driver (the coordinator approved its design on 11-16).
  - One pool of slots serves both arms. Boards run largest first; board k runs off then on when k is even, and on
    then off when k is odd. A free slot takes the next job that fits in memory, by run_set's admission rule.
  - Each job is its own process (`t2r_job.py`). It gets fresh copies of the one template: a byte copy of
    `/root/pcbr/xdg/config` whose start_lock listing hash must be `d9c873407d0423a8`. The copies go in
    `<out>/kcfg/<arm>/<queue>/<id>[.r<n>]/`:
    - `board/` is the board process's copy, in place of run_set's `kcfg/wK`;
    - `judge/` is the judge step's copy, in place of start_lock's `judgecfg/<set>`;
    - each copy has an empty cache and is checked against the template.
  - Locks are per slot.
  - The error rule: after the pass, every error row, and every job that left no row, is rerun alone, at most 2 times.
    - The old `boards/<id>` and `judge/<id>` are renamed `<id>.err<n>` and kept.
    - The rerun row is appended, and the last row of an id wins.
    - A board that still errors is dropped from both arms and named. More than 5 dropped makes the run VOID.
  - Outputs:
    - `LEDGER.jsonl` holds, per job start and end: slot, config dir, copy hashes, pid, UTC, load, cgroup GB, rc,
      error and peak GB.
    - `POOL_DONE.json` and `POOL.md` hold the error counts per arm before and after the reruns, the imbalance flag,
      the dropped boards, VOID, and each error's time, slot and load.
    - `steps` joins the KiCad step log with the ledger: arm, slot and start order.
- **`t2r_job.py`**: one job.
  - It imports the tag's `box/run_set.py`, unedited, and calls its `Driver.work`. The row, box_meta and ledger lines
    are therefore run_set's.
  - Only these are swapped:
    - the board process's lock and config paths inside the tag's own template string;
    - an inter-process lock for the shared rows.jsonl;
    - write_running, which writes to the job's own status file.
  - `finish` is Driver.run's tail: tables, the backstop column and DONE.json.
- `t2r_ident.py`: the identity check.
- `t2r_ptest.sh`: the 4-board test.
  - Boards: the smoke's 4 boards, with the same seeds and arms, through t2r_pool.py (8 slots x 4 threads, both
    queues in one pool).
  - Then: the v2 rejudge, t2r_valid, t2_pair, the KiCad steps and the identity check against the smoke.

## Identity check: the exact excluded-field list (written before the test ran)
Director 11-16: every test row must equal its smoke row, and time fields are the only exception. A `*` stands for
any one key or list index.

**Excluded from the arm rows (wall-clock time fields):**
`time_s`, `time_s_base`, `time_s_cands`, `bench_wall_s`, `lock_wait_s`, `judge_x_s`, `t_apply_s`, `t_drc_s`,
`t_ref_judge_s`, `t_signoff_s`, `stage_s.*`, `pipeline.*.s`, `pipeline.*.lock_wait_s`, `detail_stats.seconds`,
`detail_stats.seconds_negotiation`, `detail_stats.seconds_ph_commit`, `detail_stats.seconds_ph_par_busy`,
`detail_stats.seconds_ph_par_slots`, `detail_stats.seconds_ph_par_wall`, `detail_stats.seconds_ph_s2`,
`detail_stats.seconds_ph_scan`, `detail_stats.seconds_ph_seq_plan`, `detail_stats.seconds_search`,
`detail_stats.seconds_setup`, `opt_stats.seconds`, `cands.*.time_s`, `gens.*.time_s`.

**Excluded from the v2 rejudge rows:** the same list, plus `rejudge.t` (a UTC stamp).

**Differ by construction, so normalised and then compared, not excluded:** in every string, each side's own set dir
becomes `<SET>` and each side's own rejudge out dir becomes `<V2>`. This touches `board`, `pipeline.S0j.judge_dir`
and `rejudge.set`.

**Not in any row, so not compared:** worker slot, config dir, PID and the ledger / box_meta UTC stamps. They are
recorded in `LEDGER.jsonl`, `box_meta.jsonl` and `box_done_<run>.jsonl`.

**Compared even though the names look like times:**
- the work-clock fields, which are deterministic by design and are the 600 det-s cap's measure: `t_det_s`,
  `t_det_inherited_s3`, `pipeline.*.t_det_s`, `cands.*.t_det_s`, `gens.*.t_det_s`, `gens.*.bound_det_s`,
  `detail_stats.seconds_work`, `opt_stats.seconds_work`, and `detail_stats.attempt_*` (which holds `work_s=`);
- the verdict `c5_time` and the count `opt_stats.t_junctions_split`.

Everything else is compared as it is, including the picks (`kept_gen`, `kept`, `kept_dir`, `cands`, `gens`), F's
record (`f`), the v7 fields (`fab_floor.*`, `fab_inputs`, `router_contract_*`) and the v2 rejudge rows.
Any difference stops the run, and it is reported to the coordinator.

Verdicts:
- `IDENTICAL`.
- `WORKCLOCK_ONLY`: every mismatch is in a work-clock field and everything else matches. This is not VOID. The run stops, and the
  differences are reported field by field; the director decides (coordinator 11-16).
- `DIFFERS`: any other mismatch.

## R4 (11-16)
The director's ruling R4 (ledger 11-16 11:23; kept_board.pcbr approved 11:24): T2R's v2 copy is judged again on the
copper the run kept. R1 (`t2r_9c73490_full_ro`) stays on file as it is, marked "测量 bug：v2 判的是基线铜"; it is not a
verdict.
- `rejudge_l0_kept.py` (its own commit, c117e82): the tag's `box/rejudge_l0.py` (judge 839caa6, blob 5c37c137) with
  one change, in `cmd_one`. Where the run kept a generator candidate, it copies `boards/<id>/kept.routes` over
  `opt.routes`, and `kept_board.pcbr` over `board.pcbr` when that file exists (router 9c73490's
  `pipeline._install_kept`). It records the two files read and their sha256 in `row["rejudge"]` and the REJUDGE line.
- `t2r_r4_ctl.py`: the controls. They read the `t2r_ro.py verdicts` files (R4 v2, R1 v2, R1 v7) and the R4 rows:
  - control 1: on base-kept boards, the R4 entry equals R1's on every per-board field `t2r_ro.py verdicts` writes;
  - control 2: on generator-kept boards, R4's own vias and WL equal v7's (the run's kept row), exactly;
  - every board is present; per board, the routes and board file the sign-off read have the sha256 of the pair the
    run signed off (`cand/<gen>/opt.routes` and `cand/<gen>/board.pcbr`; base boards: `opt.routes` and `board.pcbr`);
  - the boards read with kept_board.pcbr are counted (the `R4_CTL KEPT_BOARD` line, also in the read-out's notes);
  - any mismatch: `R4_CTL FAIL`, exit 2, and the run stops before the report.
- `t2r_r4.sh <log dir>`: the box run.
  - Order: after G's crash-retry identity test (A) and S5 U1 (B), never beside U1. Its quiet check refuses to start
    while either runs.
  - Steps: the quiet check and RUNARGS.txt; sha256 checks of the kit, the frozen scripts and R1's inputs; the rejudge
    per set (the call of t2r_full.sh:82 with the new script and out dir); t2r_valid.py --v2; the frozen t2r_ro.py
    verdicts; the controls; NOTES.txt; the frozen t2r_ro.py report (t2r_ro.sh:77-85's arguments, with the new v2
    files, VALID_v2 and notes).
  - Outputs: `R/t2r_9c73490_full_r4/` (v2k_<set>/, v2k_<set>.log, VALID_v2.txt) and `R/t2r_9c73490_full_r4_ro/`
    (v2_<set>.json, R4_CTL.txt, NOTES.txt, T2R_READOUT.md / .json, report.log, ENV.txt, KIT.sha256 and
    R1_INPUTS.sha256 with their checks, and the marker T2R_R4_DONE). Nothing of R1 is changed or deleted.
- The PC fixture test is in `results/T2R_R4_KIT/` (r4_kit_test.py; the results are in run2/RESULTS.txt).
